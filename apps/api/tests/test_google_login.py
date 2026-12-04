import base64
import hashlib
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from joserfc import jwt
from joserfc.jwk import KeySet, RSAKey
from sqlalchemy import func, select

from app.auth import google
from app.config import Settings
from app.db import utcnow
from app.main import configure_logging, create_app
from app.models import AuthIdentity, OAuthAttempt, Session, User


@pytest.fixture
def google_client():
    """テスト用Google設定と独立したレート制限で認証APIを呼べるクライアントを用意する。"""
    google._buckets.clear()
    settings = Settings(
        app_env="local",
        dev_login_enabled=False,
        google_client_id="test-client",
        google_client_secret="test-secret",
        google_redirect_uri="http://localhost:8000/api/v1/auth/google/callback",
        web_origin="http://localhost:3000",
        finalizer_interval_seconds=0,
    )
    return TestClient(create_app(settings), follow_redirects=False)


@pytest.fixture
def signer(monkeypatch):
    """Google公開鍵取得とコード交換を模擬し、テスト用鍵で署名したIDトークンを供給する。"""
    key = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
    monkeypatch.setattr(
        google,
        "load_google_keys",
        # 公開鍵取得をテスト用の署名鍵へ置き換え、外部通信なしで署名検証する。
        lambda: KeySet.import_key_set(
            {"keys": [key.as_dict(private=False)]},
        ),
    )

    def configure(expected_nonce, **overrides):
        """指定nonceとclaim上書き値から署名トークンを作り、コード交換の応答として返す。"""
        claims = {
            "iss": "https://accounts.google.com",
            "aud": "test-client",
            "sub": "google-person-1",
            "email": "member@example.test",
            "email_verified": True,
            "nonce": expected_nonce,
            "iat": int(time.time()),
            "exp": int(time.time()) + 600,
        }
        claims.update(overrides)
        token = jwt.encode({"alg": "RS256", "kid": "test-key"}, claims, key)
        monkeypatch.setattr(
            # Googleとのコード交換を模擬し、指定した検証用IDトークンを返す。
            google.OAuth2Client, "fetch_token", lambda *_a, **_k: {"id_token": token}
        )
        return token

    return configure


def begin(client, return_to="/me"):
    """認証を開始し、scopeとPKCEを確認してstate・nonceをテストへ渡す。"""
    response = client.get("/api/v1/auth/google/start", params={"return_to": return_to})
    assert response.status_code == 302
    query = parse_qs(urlsplit(response.headers["location"]).query)
    assert query["scope"] == ["openid email profile"]
    assert query["code_challenge_method"] == ["S256"]
    assert "code_verifier" not in query
    return query["state"][0], query["nonce"][0]


def finish(client, state):
    """認可コード付きcallbackを呼び、認証完了または拒否の応答を取得する。"""
    return client.get(
        "/api/v1/auth/google/callback", params={"state": state, "code": "test-code"}
    )


def test_google_signup_nickname_and_relogin(google_client, signer, db):
    """初回登録・公開名設定・メール変更後の再ログインと旧セッション失効を確認する。"""
    state, nonce = begin(google_client)
    signer(nonce, name="Private real name", picture="https://example.test/private.jpg")
    response = finish(google_client, state)
    assert response.status_code == 302
    assert response.headers["location"].startswith(
        "http://localhost:3000/login?setup=1"
    )
    me = google_client.get("/api/v1/me").json()
    assert me["displayName"] is None
    assert (
        google_client.patch("/api/v1/me", json={"displayName": "   "}).status_code
        == 422
    )
    assert (
        google_client.patch(
            "/api/v1/me", json={"displayName": "  ニックネーム  "}
        ).json()["displayName"]
        == "ニックネーム"
    )
    old_cookie = google_client.cookies.get("session")
    state, nonce = begin(google_client)
    signer(nonce, email="changed@example.test")
    response = finish(google_client, state)
    assert response.headers["location"] == "http://localhost:3000/me"
    assert google_client.cookies.get("session") != old_cookie
    assert db.scalar(select(func.count()).select_from(User)) == 1
    assert db.scalar(select(AuthIdentity)).email == "changed@example.test"
    old = TestClient(google_client.app)
    old.cookies.set("session", old_cookie)
    assert old.get("/api/v1/me").status_code == 401


@pytest.mark.parametrize(
    "claims",
    [
        {"iss": "https://evil.example"},
        {"aud": "other-client"},
        {"exp": 1},
        {"nonce": "wrong"},
        {"email_verified": False},
        {"email_verified": "true"},
        {"azp": "other-client"},
        {"aud": ["test-client", "other"]},
    ],
)
def test_invalid_claims_do_not_create_member(google_client, signer, db, claims):
    """不正なIDトークンclaimでは会員を作成せずログインも成立しないことを確認する。"""
    state, nonce = begin(google_client)
    signer(nonce, **claims)
    assert "authError=failed" in finish(google_client, state).headers["location"]
    assert google_client.get("/api/v1/me").status_code == 401
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_invalid_signature(google_client, signer, monkeypatch, db):
    """署名が不正なトークンでセッションを発行しないことを確認する。"""
    state, nonce = begin(google_client)
    signer(nonce)
    other_key = RSAKey.generate_key(2048, parameters={"kid": "test-key"})
    monkeypatch.setattr(
        google,
        "load_google_keys",
        # 公開鍵取得をテスト用の署名鍵へ置き換え、外部通信なしで署名検証する。
        lambda: KeySet.import_key_set(
            {"keys": [other_key.as_dict(private=False)]},
        ),
    )
    assert "authError=failed" in finish(google_client, state).headers["location"]
    assert db.scalar(select(func.count()).select_from(Session)) == 0


def test_state_browser_expiry_and_replay(google_client, signer, db):
    """state不一致・別ブラウザ・期限切れ・認証要求再利用を拒否することを確認する。"""
    state, nonce = begin(google_client)
    signer(nonce)
    other = TestClient(google_client.app, follow_redirects=False)
    assert "authError=failed" in finish(other, state).headers["location"]
    assert (
        "authError=failed" in finish(google_client, "wrong-state").headers["location"]
    )
    # 不正stateの応答はCookieを消すため、新しい要求からやり直す。
    state, nonce = begin(google_client)
    signer(nonce)
    browser = google_client.cookies.get("oauth_browser")
    finish(google_client, state)
    google_client.cookies.set("oauth_browser", browser)
    assert "authError=failed" in finish(google_client, state).headers["location"]
    state, nonce = begin(google_client)
    attempt = db.get(OAuthAttempt, google.digest(state))
    attempt.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert "authError=failed" in finish(google_client, state).headers["location"]


def test_cancelled_and_provider_failure(google_client, monkeypatch):
    """キャンセルと外部処理失敗を安全なエラーへ変換し、秘密を漏らさないことを確認する。"""
    state, _ = begin(google_client)
    response = google_client.get(
        "/api/v1/auth/google/callback",
        params={"state": state, "error": "access_denied"},
    )
    assert "authError=cancelled" in response.headers["location"]
    state, _ = begin(google_client)

    def fail(*_a, **_k):
        """秘密を含む外部処理例外を発生させ、応答への情報漏えいがないか確認する。"""
        raise RuntimeError("SECRET_TOKEN_MUST_NOT_APPEAR")

    monkeypatch.setattr(google, "exchange_and_verify", fail)
    response = finish(google_client, state)
    assert "SECRET_TOKEN" not in str(response.headers) + response.text
    assert "authError=failed" in response.headers["location"]


def test_no_email_based_merge_and_suspended_user(google_client, signer, db):
    """同じメールでも異なるsubを統合せず、停止会員を拒否することを確認する。"""
    for sub in ("first", "second"):
        state, nonce = begin(google_client)
        signer(nonce, sub=sub)
        finish(google_client, state)
    assert db.scalar(select(func.count()).select_from(User)) == 2
    identity = db.scalar(
        select(AuthIdentity).where(AuthIdentity.provider_subject == "second")
    )
    identity.user.status = "suspended"
    db.commit()
    state, nonce = begin(google_client)
    signer(nonce, sub="second")
    assert "authError=suspended" in finish(google_client, state).headers["location"]
    assert google_client.get("/api/v1/me").status_code == 401


@pytest.mark.parametrize(
    "path",
    [
        "https://evil.test",
        "//evil.test",
        "/\\evil.test",
        "/%5cevil.test",
        "/%0d%0aLocation:evil",
        "/api/v1/auth/logout",
    ],
)
def test_safe_return_path(path):
    """危険な戻り先をルートへ置き換え、外部誘導と認証経路の誤用を防ぐことを確認する。"""
    assert google.safe_return_path(path) == "/"


def test_rate_limit_and_origin(google_client):
    """認証の連続要求と許可外Originの更新がそれぞれ429・403になることを確認する。"""
    for _ in range(20):
        assert google_client.get("/api/v1/auth/google/start").status_code == 302
    assert google_client.get("/api/v1/auth/google/start").status_code == 429
    assert (
        google_client.post(
            "/api/v1/auth/logout", headers={"Origin": "https://evil.test"}
        ).status_code
        == 403
    )


def test_pkce_verifier_is_sent_only_to_token_endpoint(
    google_client, signer, monkeypatch
):
    """verifierが開始URLに露出せず、正しいchallengeに対応してコード交換へ送られることを確認する。"""
    response = google_client.get("/api/v1/auth/google/start")
    query = parse_qs(urlsplit(response.headers["location"]).query)
    signer(query["nonce"][0])
    original = google.OAuth2Client.fetch_token

    def capture(self, url, **kwargs):
        """コード交換へ送るverifierからchallengeを再計算し、開始要求との対応を検証する。"""
        assert url == google.TOKEN_URL
        challenge = (
            base64.urlsafe_b64encode(
                hashlib.sha256(kwargs["code_verifier"].encode()).digest()
            )
            .rstrip(b"=")
            .decode()
        )
        assert challenge == query["code_challenge"][0]
        return original(self, url, **kwargs)

    monkeypatch.setattr(google.OAuth2Client, "fetch_token", capture)
    assert "setup=1" in finish(google_client, query["state"][0]).headers["location"]


def test_parallel_callback_consumes_state_once(google_client, signer, db):
    """同一callbackの同時送信でも認証要求の消費とセッション作成が1回になることを確認する。"""
    state, nonce = begin(google_client)
    signer(nonce)
    browser = google_client.cookies.get("oauth_browser")

    def call():
        """同じstateと照合Cookieでcallbackを送り、一度限りの消費を並列に確認する。"""
        client = TestClient(google_client.app, follow_redirects=False)
        client.cookies.set("oauth_browser", browser)
        return finish(client, state).headers["location"]

    with ThreadPoolExecutor(max_workers=2) as pool:
        # 同一認証要求を別スレッドから送り、一度限りの消費を検証する。
        results = list(pool.map(lambda _: call(), range(2)))
    assert sum("setup=1" in result for result in results) == 1
    assert db.scalar(select(func.count()).select_from(Session)) == 1
    assert db.scalar(select(func.count()).select_from(User)) == 1


def test_auth_access_log_hides_callback_query():
    """認証アクセスログに認可コードとstateが記録されないことを確認する。"""
    configure_logging()
    record = logging.LogRecord(
        "uvicorn.access",
        logging.INFO,
        "",
        0,
        "%s %s %s %s %s",
        (
            "client",
            "GET",
            "/api/v1/auth/google/callback?code=SECRET&state=PRIVATE",
            "1.1",
            302,
        ),
        None,
    )
    for log_filter in logging.getLogger("uvicorn.access").filters:
        log_filter.filter(record)
    assert "SECRET" not in record.getMessage()
    assert "PRIVATE" not in record.getMessage()


@pytest.mark.parametrize("missing", ["iss", "aud", "exp", "iat", "sub", "nonce", "email", "email_verified"])
def test_missing_claim_rejected(google_client, signer, db, missing):
    """必須claimが1つでも欠けた署名トークンを拒否し、会員・セッションを作らないことを確認する。"""
    state, nonce = begin(google_client)
    # 同じ署名用鍵で、必須claimを除いたトークンを生成する。
    original_encode = jwt.encode

    def without_claim(header, claims, key):
        """必須claimを1つ除いて署名し直し、欠落トークンを拒否できるか検証する。"""
        claims = dict(claims)
        claims.pop(missing)
        return original_encode(header, claims, key)

    with patch.object(jwt, "encode", side_effect=without_claim):
        signer(nonce)
    assert "authError=failed" in finish(google_client, state).headers["location"]
    assert db.scalar(select(func.count()).select_from(User)) == 0
    assert db.scalar(select(func.count()).select_from(Session)) == 0


@pytest.mark.parametrize("claims", [
    {"iat": 4102444800}, {"sub": 123}, {"sub": "x" * 256},
    {"email": 123}, {"email": "x" * 321},
])
def test_identity_claim_boundaries(google_client, signer, db, claims):
    """未来の発行時刻とsub・メールの不正な型や長さを拒否することを確認する。"""
    state, nonce = begin(google_client)
    signer(nonce, **claims)
    assert "authError=failed" in finish(google_client, state).headers["location"]
    assert db.scalar(select(func.count()).select_from(User)) == 0
    assert db.scalar(select(func.count()).select_from(Session)) == 0


@pytest.mark.parametrize("status", ["suspended", "withdrawn"])
def test_inactive_member_existing_session_and_relogin(google_client, signer, db, status):
    """停止・退会会員の既存セッション利用とGoogle再ログインを拒否することを確認する。"""
    state, nonce = begin(google_client)
    signer(nonce)
    finish(google_client, state)
    user = db.scalar(select(User))
    user.status = status
    db.commit()
    assert google_client.get("/api/v1/me").status_code == 401
    state, nonce = begin(google_client)
    signer(nonce)
    assert "authError=suspended" in finish(google_client, state).headers["location"]
    assert db.scalar(select(func.count()).select_from(Session)) == 1


@pytest.mark.parametrize("offset,accepted", [(-1, False), (0, False), (1, True)])
def test_oauth_attempt_exact_expiry(google_client, signer, db, monkeypatch, offset, accepted):
    """認証要求は期限直前のみ利用でき、期限ちょうど以降は拒否されることを確認する。"""
    state, nonce = begin(google_client)
    signer(nonce)
    now = utcnow()
    attempt = db.get(OAuthAttempt, google.digest(state))
    attempt.expires_at = now + timedelta(microseconds=offset)
    db.commit()
    # 判定時刻をテスト値に固定し、締切境界を待機なしで再現する。
    monkeypatch.setattr(google, "utcnow", lambda: now)
    response = finish(google_client, state)
    assert ("setup=1" in response.headers["location"]) is accepted
    assert db.scalar(select(func.count()).select_from(Session)) == int(accepted)

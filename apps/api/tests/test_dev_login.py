"""Feature AUTH-002: 開発用ログインとセッションのテスト（ADR-0008）。"""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.config import Settings, UnsafeSettingsError, validate_settings
from app.db import utcnow
from app.main import create_app
from app.models import AuthIdentity, Session, User


def login(client: TestClient, name: str = "seller1"):
    """指定表示名の開発会員でログインし、セッション検証の準備をする。"""
    return client.post("/api/v1/dev/login", json={"displayName": name})


# --- 安全策 -------------------------------------------------------------------


@pytest.mark.parametrize("app_env", ["production", "staging", "LOCAL", ""])
def test_dev_login_refuses_to_start_outside_local(app_env):
    """ローカル以外で開発用ログインを有効にすると起動を拒否することを確認する。"""
    settings = Settings(app_env=app_env, dev_login_enabled=True)
    with pytest.raises(UnsafeSettingsError):
        validate_settings(settings)
    with pytest.raises(UnsafeSettingsError):
        create_app(settings)


def test_app_env_defaults_to_production(monkeypatch):
    """環境指定がないと本番として安全に扱うことを確認する。"""
    monkeypatch.delenv("APP_ENV", raising=False)
    assert Settings(_env_file=None).app_env == "production"


def test_empty_env_values_fall_back_to_defaults(monkeypatch):
    # `.env.example` を写して値を空にしたままでも起動できること
    """空の環境変数が安全な既定値へフォールバックすることを確認する。"""
    monkeypatch.setenv("APP_ENV", "")
    monkeypatch.setenv("DEV_LOGIN_ENABLED", "")
    settings = Settings(_env_file=None)
    assert settings.app_env == "production"
    assert settings.dev_login_enabled is False


def test_dev_login_route_does_not_exist_when_disabled():
    """開発用ログイン無効時にはそのURLを公開しないことを確認する。"""
    client = TestClient(create_app(Settings(app_env="local", dev_login_enabled=False)))
    assert login(client).status_code == 404


def test_session_cookie_is_secure_outside_local():
    """本番用設定がSecureとホスト限定Cookie名を使うことを確認する。"""
    settings = Settings(app_env="production")
    assert settings.session_cookie_secure is True
    assert settings.session_cookie_name == "__Host-session"


# --- ログイン・セッション ------------------------------------------------------


def test_dev_login_creates_user_and_session(client, db):
    """開発用会員とセッションを作り、保護属性付きCookieを返すことを確認する。"""
    response = login(client, "seller1")

    assert response.status_code == 200
    body = response.json()
    assert body["displayName"] == "seller1"
    assert body["role"] == "member"
    cookie = response.headers["set-cookie"]
    assert "HttpOnly" in cookie
    assert "SameSite=lax" in cookie

    identity = db.scalar(select(AuthIdentity).where(AuthIdentity.provider_subject == "seller1"))
    assert identity.provider == "dev"
    assert db.scalar(select(func.count()).select_from(Session)) == 1


def test_session_token_is_stored_only_as_hash(client, db):
    """生のセッショントークンをDBに残さずハッシュだけを保存することを確認する。"""
    response = login(client)
    token = client.cookies.get("session")

    stored = db.scalar(select(Session.token_hash))
    assert token and stored != token
    assert len(stored) == 64
    assert response.status_code == 200


def test_same_display_name_logs_in_as_same_user(client, db):
    """開発用ログインで同じ表示名が同一会員として扱われることを確認する。"""
    first = login(client, "buyer1").json()
    second = login(client, "buyer1").json()

    assert first["id"] == second["id"]
    assert db.scalar(select(func.count()).select_from(User)) == 1


def test_me_returns_logged_in_user(client):
    """会員情報APIがログイン中の本人を返すことを確認する。"""
    user = login(client, "buyer1").json()

    response = client.get("/api/v1/me")

    assert response.status_code == 200
    assert response.json() == user


def test_me_requires_login(client):
    """会員情報APIが未認証では401になることを確認する。"""
    response = client.get("/api/v1/me")

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHENTICATED"


def test_logout_revokes_session(client, db):
    """ログアウト後に古いCookieを再利用しても認証できないことを確認する。"""
    login(client)
    token = client.cookies.get("session")

    assert client.post("/api/v1/auth/logout").status_code == 204

    # Cookie を消されても、古いトークンを持ち続ける攻撃者を想定して、元のトークンで確認する。
    client.cookies.set("session", token)
    assert client.get("/api/v1/me").status_code == 401
    assert db.scalar(select(Session.revoked_at)) is not None


def test_expired_session_is_rejected(client, db):
    """有効期限を過ぎたセッションを拒否することを確認する。"""
    login(client)
    session = db.scalar(select(Session))
    session.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()

    assert client.get("/api/v1/me").status_code == 401


def test_suspended_user_is_logged_out_and_cannot_log_in(client, db):
    """利用停止会員の既存セッションと再ログインをともに拒否することを確認する。"""
    login(client, "bad_user")
    user = db.scalar(select(User))
    user.status = "suspended"
    db.commit()

    assert client.get("/api/v1/me").status_code == 401
    response = login(client, "bad_user")
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ACCOUNT_SUSPENDED"


@pytest.mark.parametrize("name", ["", "x" * 31])
def test_display_name_length_is_validated(client, name):
    """開発用ログインの表示名に長さ制限が適用されることを確認する。"""
    assert login(client, name).status_code == 422

"""認証の判断処理。HTTP・実DB・Google通信を使用しない。"""
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import ValidationError

from app.auth import sessions
from app.auth.google import safe_return_path
from app.auth.router import NicknameRequest


@pytest.mark.parametrize(
    "offset,revoked,exists,valid",
    [(-1, False, True, False), (0, False, True, False),
     (1, False, True, True), (1, True, True, False),
     (1, False, False, False)],
)
def test_session_expiry_boundary(monkeypatch, offset, revoked, exists, valid):
    """固定時刻で期限直前・同時・直後と失効・不存在を比較し、有効なセッションだけを許可する。"""
    now = datetime(2026, 12, 4, 0, 0, 0)
    # 判定時刻をテスト値に固定し、締切境界を待機なしで再現する。
    monkeypatch.setattr(sessions, "utcnow", lambda: now)
    record = SimpleNamespace(
        expires_at=now + timedelta(microseconds=offset),
        revoked_at=now if revoked else None,
    )
    db = Mock()
    db.scalar.return_value = record if exists else None
    result = sessions.find_valid_session(db, "test-session")
    assert result is (record if valid else None)


@pytest.mark.parametrize("value,expected", [
    ("/", "/"), ("/me?tab=bids", "/me?tab=bids"),
    ("/login", "/"), ("/api/v1/me", "/"),
    ("/" + "a" * 1500, "/"), ("https://evil.test", "/"),
    ("//evil.test", "/"), ("/%0aevil", "/"),
])
def test_return_path(value, expected):
    """安全なサイト内パスを保持し、不正な戻り先をルートへ置き換えることを確認する。"""
    assert safe_return_path(value) == expected


@pytest.mark.parametrize("value,expected", [("a", "a"), ("あ" * 30, "あ" * 30), ("  名前  ", "名前")])
def test_nickname_valid(value, expected):
    """有効な文字数と前後空白の除去後にニックネームが受理されることを確認する。"""
    assert NicknameRequest(displayName=value).display_name == expected


@pytest.mark.parametrize("body", [
    {}, {"displayName": ""}, {"displayName": "   "},
    {"displayName": "あ" * 31}, {"displayName": None},
    {"displayName": 123}, {"displayName": []},
])
def test_nickname_invalid(body):
    """空・上限超過・型不正・欠落のニックネームが検証エラーになることを確認する。"""
    with pytest.raises(ValidationError):
        NicknameRequest(**body)

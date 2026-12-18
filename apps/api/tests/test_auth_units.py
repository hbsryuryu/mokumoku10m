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
    now = datetime(2026, 12, 4, 0, 0, 0)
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
    assert safe_return_path(value) == expected


@pytest.mark.parametrize("value,expected", [("a", "a"), ("あ" * 30, "あ" * 30), ("  名前  ", "名前")])
def test_nickname_valid(value, expected):
    assert NicknameRequest(displayName=value).display_name == expected


@pytest.mark.parametrize("body", [
    {}, {"displayName": ""}, {"displayName": "   "},
    {"displayName": "あ" * 31}, {"displayName": None},
    {"displayName": 123}, {"displayName": []},
])
def test_nickname_invalid(body):
    with pytest.raises(ValidationError):
        NicknameRequest(**body)

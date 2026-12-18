"""プロフィール更新の本人限定・識別情報維持・入力条件を一時DBで確認する。"""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.db import utcnow
from app.models import AuthIdentity, Session, User


def test_profile_changes_only_current_members_name(client, db):
    """別会員や認証ID・ロールを変えずに、本人の公開名だけを保存する。"""
    first = client.post("/api/v1/dev/login", json={"displayName": "before"}).json()
    identity = db.scalar(select(AuthIdentity))
    subject = identity.provider_subject
    identity_id = identity.id
    other = TestClient(client.app)
    other_user = other.post("/api/v1/dev/login", json={"displayName": "other"}).json()

    response = client.patch("/api/v1/me", json={
        "displayName": "  変更した名前  ", "id": other_user["id"], "role": "admin",
    })

    assert response.status_code == 200
    assert response.json() == {**first, "displayName": "変更した名前"}
    assert client.get("/api/v1/me").json() == response.json()
    assert other.get("/api/v1/me").json() == other_user
    db.expire_all()
    identity = db.get(AuthIdentity, identity_id)
    assert identity.user_id == first["id"]
    assert identity.provider_subject == subject


@pytest.mark.parametrize("name", ["a", "あ" * 30, "😀" * 30])
def test_profile_accepts_name_boundaries(client, name):
    """文字種によらずUnicodeコードポイントで1〜30文字の公開名を保存できる。"""
    client.post("/api/v1/dev/login", json={"displayName": "before"})
    response = client.patch("/api/v1/me", json={"displayName": name})
    assert response.status_code == 200
    assert response.json()["displayName"] == name


@pytest.mark.parametrize("body", [
    {}, {"displayName": ""}, {"displayName": " \t\n "},
    {"displayName": "あ" * 31}, {"displayName": "😀" * 31},
    {"displayName": None}, {"displayName": 123},
])
def test_profile_rejects_invalid_input_without_changes(client, body):
    """不正入力を422で拒否し、保存済みの公開名を維持する。"""
    original = client.post("/api/v1/dev/login", json={"displayName": "before"}).json()
    assert client.patch("/api/v1/me", json=body).status_code == 422
    assert client.get("/api/v1/me").json() == original


@pytest.mark.parametrize("state", ["guest", "suspended", "withdrawn", "revoked", "expired"])
def test_profile_requires_valid_active_member(client, db, state):
    """未認証・無効会員・無効セッションによる公開名更新を拒否する。"""
    if state != "guest":
        client.post("/api/v1/dev/login", json={"displayName": "before"})
        if state in {"suspended", "withdrawn"}:
            db.scalar(select(User)).status = state
        else:
            session = db.scalar(select(Session))
            if state == "revoked":
                session.revoked_at = utcnow()
            else:
                session.expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert client.patch("/api/v1/me", json={"displayName": "changed"}).status_code == 401
    if state != "guest":
        db.expire_all()
        assert db.scalar(select(User)).display_name == "before"

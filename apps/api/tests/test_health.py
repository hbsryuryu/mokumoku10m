from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_returns_ok():
    """ヘルスチェックがAPIとDBの稼働状態を返すことを確認する。"""
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_sqlite_foreign_keys_enabled():
    """SQLite接続で外部キー制約が有効になっていることを確認する。"""
    from sqlalchemy import text

    from app.db import engine

    if engine.dialect.name != "sqlite":
        return
    with engine.connect() as connection:
        assert connection.execute(text("PRAGMA foreign_keys")).scalar() == 1

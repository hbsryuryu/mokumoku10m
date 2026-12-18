"""テスト共通の準備。

- テスト専用の SQLite3 ファイルを一時フォルダに作り、開発用の DB には触れない。
- テーブルは本番と同じく Alembic のマイグレーションで作る（マイグレーション自体のテストも兼ねる）。
- 各テストの後に、初期データ（カテゴリ）以外の行を消す。
"""

import os
import tempfile
from pathlib import Path

# app を import する前に環境変数を決める（DB の接続先は import 時に決まるため）。
_TMP_DIR = tempfile.mkdtemp(prefix="mokumoku-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP_DIR) / 'test.sqlite3'}"
os.environ["APP_ENV"] = "local"
os.environ["DEV_LOGIN_ENABLED"] = "true"
# 終了処理の定期実行は止め、テストでは run_once などを直接呼ぶ（タイミングに依存しないため）
os.environ["FINALIZER_INTERVAL_SECONDS"] = "0"
for _key in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI"):
    os.environ[_key] = ""

import pytest  # noqa: E402
from alembic import command  # noqa: E402
from alembic.config import Config  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import delete  # noqa: E402

from app.config import Settings  # noqa: E402
from app.db import SessionLocal  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import (  # noqa: E402
    Auction,
    AuthIdentity,
    Bid,
    BidRequest,
    Listing,
    Order,
    OAuthAttempt,
    Session,
    User,
)

API_DIR = Path(__file__).resolve().parents[1]


def alembic_config() -> Config:
    """一時テストDBへ本番と同じマイグレーションを適用できる設定を作る。"""
    config = Config(str(API_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(API_DIR / "alembic"))
    return config


@pytest.fixture(scope="session", autouse=True)
def migrated_database():
    """テスト開始時に一時DBを最新スキーマへ移行し、開発DBから隔離する。"""
    command.upgrade(alembic_config(), "head")
    yield


@pytest.fixture(autouse=True)
def clean_tables():
    """テスト後にカテゴリ以外のデータを依存順に消し、次のケースへ状態を持ち越さない。"""
    yield
    with SessionLocal() as db:
        # 外部キーの依存の逆順に消す。カテゴリは初期データなので残す。
        for model in (OAuthAttempt, BidRequest, Order, Bid, Auction, Listing, Session, AuthIdentity, User):
            db.execute(delete(model))
        db.commit()


@pytest.fixture
def local_settings() -> Settings:
    """開発用ログインを有効、定期ジョブを無効にしたテスト設定を提供する。"""
    return Settings(app_env="local", dev_login_enabled=True, finalizer_interval_seconds=0)


@pytest.fixture
def client(local_settings) -> TestClient:
    """ローカル設定のAPIクライアントを提供し、HTTP経由の統合テストを可能にする。"""
    return TestClient(create_app(local_settings))


@pytest.fixture
def db():
    """テストDBのセッションをケース内へ渡し、終了時に接続を閉じる。"""
    with SessionLocal() as session:
        yield session

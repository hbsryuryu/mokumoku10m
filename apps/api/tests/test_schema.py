"""テーブル定義（DB の制約）のテスト。アプリの入力チェックをすり抜けても、DB が不正な値を拒否することを確かめる。"""

from datetime import datetime, timedelta, timezone

import pytest
from alembic import command
from sqlalchemy import create_engine, inspect, select
from sqlalchemy.exc import IntegrityError

from app.db import utcnow
from app.models import Auction, AuthIdentity, Category, Listing, User
from tests.conftest import alembic_config


def make_user(db, name="seller1") -> User:
    """DB制約検証に必要な会員を作成する。"""
    user = User(display_name=name)
    db.add(user)
    db.flush()
    return user


def make_listing(db, seller: User, **overrides) -> Listing:
    """DB制約検証に必要な出品を指定項目で作成する。"""
    category = db.scalar(select(Category).order_by(Category.sort_order))
    values = dict(
        seller_id=seller.id,
        category_id=category.id,
        title="木の持ち手の小さなかご",
        description="数回使用しました。",
        condition="like_new",
        shipping_payer="seller",
        shipping_method="ゆうパケット",
        start_price=1000,
        duration_hours=72,
    )
    values.update(overrides)
    listing = Listing(**values)
    db.add(listing)
    db.flush()
    return listing


def assert_rejected(db, obj):
    """制約違反の保存が失敗することを確認し、セッションをロールバックして後続へ備える。"""
    db.add(obj)
    with pytest.raises(IntegrityError):
        db.flush()
    db.rollback()


def test_categories_are_seeded(db):
    """マイグレーションでカテゴリ初期データが投入されることを確認する。"""
    names = db.scalars(select(Category.name).order_by(Category.sort_order)).all()
    assert names == ["ファッション", "インテリア", "本・ホビー", "家電", "その他"]


def test_same_provider_subject_cannot_create_two_users(db):
    """同じ認証プロバイダーとsubの組を複数会員へ登録できないことを確認する。"""
    user1, user2 = make_user(db, "a"), make_user(db, "b")
    db.add(AuthIdentity(user_id=user1.id, provider="google", provider_subject="sub-1"))
    db.flush()
    assert_rejected(db, AuthIdentity(user_id=user2.id, provider="google", provider_subject="sub-1"))


def test_unknown_provider_is_rejected(db):
    """許可されていない認証プロバイダーをDB制約で拒否することを確認する。"""
    user = make_user(db)
    assert_rejected(db, AuthIdentity(user_id=user.id, provider="twitter", provider_subject="x"))


def test_foreign_keys_are_enforced(db):
    # ADR-0006: SQLite3 でも外部キー制約が有効になっていること
    """存在しない関連IDの保存を外部キー制約が拒否することを確認する。"""
    assert_rejected(db, AuthIdentity(user_id=999_999, provider="dev", provider_subject="ghost"))


@pytest.mark.parametrize(
    "overrides",
    [
        {"title": ""},
        {"title": "あ" * 61},
        {"description": "あ" * 501},
        {"condition": "broken"},
        {"shipping_payer": "nobody"},
        {"version": 0},
        {"start_price": 0},
        {"buyout_price": 1000},  # 開始価格と同じ
        {"duration_hours": 12},  # 13時間未満
        {"duration_hours": 7 * 24 + 12},  # 7日11時間を超える
    ],
)
def test_listing_constraints(db, overrides):
    """出品の金額・状態などの不正値をDB制約が拒否することを確認する。"""
    seller = make_user(db)
    db.commit()
    with pytest.raises(IntegrityError):
        make_listing(db, seller, **overrides)
    db.rollback()


def test_listing_defaults(db):
    """出品の既定値が想定した状態と条件になることを確認する。"""
    listing = make_listing(db, make_user(db))
    assert listing.status == "draft"
    assert listing.version == 1


def make_auction(listing, **overrides) -> Auction:
    """指定出品のオークションモデルを構築し、不正値を上書きしてDB制約の検証に使えるようにする。"""
    now = utcnow()
    values = dict(
        listing_id=listing.id,
        start_price=1000,
        starts_at=now,
        ends_at=now + timedelta(days=3),
        original_ends_at=now + timedelta(days=3),
        current_price=1000,
    )
    values.update(overrides)
    return Auction(**values)


@pytest.mark.parametrize(
    "overrides",
    [
        {"start_price": 0},
        {"start_price": 10_000_001},
        {"buyout_price": 1000},  # 開始価格と同じ（より高くないといけない）
        {"buyout_price": 10_000_001},
        {"status": "unknown"},
    ],
)
def test_auction_constraints(db, overrides):
    """オークションの金額・状態・期間の不正値をDB制約が拒否することを確認する。"""
    listing = make_listing(db, make_user(db))
    db.commit()
    assert_rejected(db, make_auction(listing, **overrides))


def test_one_auction_per_listing(db):
    """1つの出品にオークションを重複作成できないことを確認する。"""
    listing = make_listing(db, make_user(db))
    db.add(make_auction(listing))
    db.flush()
    assert_rejected(db, make_auction(listing))


def test_auction_defaults_follow_adr_0007(db):
    """オークションの既定条件がADR-0007に従うことを確認する。"""
    listing = make_listing(db, make_user(db))
    auction = make_auction(listing)
    db.add(auction)
    db.flush()
    assert auction.auto_extension is True
    assert auction.status == "active"


def test_datetimes_are_returned_in_utc(db):
    """日時を読み出すとUTCのタイムゾーン付きになることを確認する。"""
    user = make_user(db)
    db.commit()
    db.expire_all()
    loaded = db.get(User, user.id)
    assert loaded.created_at.tzinfo == timezone.utc


def test_naive_datetime_is_rejected(db):
    """タイムゾーンなしの日時を保存できないことを確認する。"""
    user = User(display_name="x", created_at=datetime(2026, 1, 1))
    db.add(user)
    with pytest.raises(Exception, match="タイムゾーン"):
        db.flush()
    db.rollback()


def test_migration_can_downgrade_and_upgrade(tmp_path, monkeypatch):
    """マイグレーションを空の DB に適用し、元に戻せることを確かめる（別の DB ファイルで実行）。"""
    import app.db

    url = f"sqlite:///{tmp_path / 'migration.sqlite3'}"
    other_engine = create_engine(url)
    monkeypatch.setattr(app.db, "engine", other_engine)
    # alembic/env.py は実行のたびに app.db.engine を読むので、差し替えた DB に適用される。
    config = alembic_config()
    command.upgrade(config, "head")
    assert "auctions" in inspect(other_engine).get_table_names()
    command.downgrade(config, "base")
    assert inspect(other_engine).get_table_names() == ["alembic_version"]
    command.upgrade(config, "head")

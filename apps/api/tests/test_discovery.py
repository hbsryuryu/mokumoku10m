"""画像の安全性・ウォッチの本人分離・入札中一覧と競合を一時DBで検証する。"""

import os
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from io import BytesIO
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import func, select

from app.db import utcnow
from app.discovery import router as discovery
from app.models import Auction, Category, Listing, ListingImage, User, WatchlistItem


def image_bytes(format="PNG", size=(20, 10)):
    """メタデータ付きの小さな検証画像を生成し、原画像を外部から取得せずテストする。"""
    image = Image.new("RGB", size, "red")
    out = BytesIO()
    exif = Image.Exif()
    exif[315] = "private-location-marker"
    image.save(out, format=format, exif=exif)
    return out.getvalue()


@pytest.fixture
def seller(client):
    """画像を管理するテスト出品者を用意する。"""
    client.post("/api/v1/dev/login", json={"displayName": "seller"})
    return client


@pytest.fixture
def draft(seller, db):
    """画像なしの下書きを作り、版番号を使った画像変更の起点とする。"""
    response = seller.post("/api/v1/listings", json={
        "title": "画像テスト", "description": "説明", "categoryId": db.scalar(select(Category.id)),
        "condition": "new", "shippingPayer": "seller", "shippingMethod": "郵送",
        "startPriceYen": 100, "durationHours": 24,
    })
    assert response.status_code == 201
    return response.json()


def member(seller, name="buyer"):
    """Cookieを分離した別会員のAPIクライアントを作る。"""
    client = TestClient(seller.app)
    assert client.post("/api/v1/dev/login", json={"displayName": name}).status_code == 200
    return client


def upload(client, draft, version=1, content=None, content_type="image/png"):
    """指定した画像と版でアップロードし、HTTP結果を検証へ渡す。"""
    return client.post(f"/api/v1/listings/{draft['id']}/images?expectedVersion={version}",
                       content=image_bytes() if content is None else content,
                       headers={"Content-Type": content_type})


def publish(seller, draft, version=1):
    """指定版の下書きを公開し、画像の公開範囲と一覧機能を検証できるようにする。"""
    response = seller.post(f"/api/v1/listings/{draft['id']}/publish", json={"expectedVersion": version})
    assert response.status_code == 200
    return response.json()


@pytest.mark.parametrize("format,mime", [("PNG", "image/png"), ("JPEG", "image/jpeg"), ("WEBP", "image/webp")])
def test_image_normalization_and_visibility(seller, draft, format, mime):
    """実体をJPEG化してメタデータを除去し、下書き画像の漏えいを防いで公開後だけゲストへ返す。"""
    response = upload(seller, draft, content=image_bytes(format, (2000, 20)), content_type=mime)
    assert response.status_code == 201
    assert response.json()["version"] == 2
    url = response.json()["image"]["url"]
    assert response.json()["image"]["width"] == 1600
    guest = TestClient(seller.app)
    assert guest.get(url).status_code == 404
    assert member(seller).get(url).status_code == 404
    content = seller.get(url)
    assert content.headers["content-type"] == "image/jpeg"
    assert content.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in content.headers["cache-control"]
    assert b"private-location-marker" not in content.content
    with Image.open(BytesIO(content.content)) as image:
        assert image.format == "JPEG"
        assert not image.getexif()
    listing = publish(seller, draft, 2)
    assert listing["images"][0]["url"] == url
    assert guest.get(url).status_code == 200
    assert guest.get("/api/v1/listings").json()["items"][0]["thumbnailUrl"] == url


@pytest.mark.parametrize("content,mime,status", [
    (b"<svg onload='alert(1)'/>", "image/png", 422),
    (b"not-an-image", "image/jpeg", 422), (b"", "image/png", 422),
    (b"anything", "image/svg+xml", 415),
    (b"x" * (5 * 1024 * 1024 + 1), "image/png", 413),
])
def test_invalid_image_does_not_change_draft(seller, draft, db, content, mime, status):
    """偽装・空・未対応形式・過大入力を拒否し、下書きの版と画像数を変更しない。"""
    assert upload(seller, draft, content=content, content_type=mime).status_code == status
    assert seller.get(f"/api/v1/listings/{draft['id']}").json()["version"] == 1
    assert db.scalar(select(func.count()).select_from(ListingImage)) == 0


def test_image_pixel_and_animation_limits(seller, draft, monkeypatch):
    """画素数超過と多フレームを拒否し、デコード負荷とアニメーションの保存を防ぐ。"""
    monkeypatch.setattr(discovery, "MAX_PIXELS", 10)
    assert upload(seller, draft).status_code == 422
    monkeypatch.setattr(discovery, "MAX_PIXELS", 20_000_000)
    out = BytesIO()
    Image.new("RGB", (10, 10), "red").save(out, format="WEBP", save_all=True,
                                         append_images=[Image.new("RGB", (10, 10), "blue")], duration=100, loop=0)
    assert upload(seller, draft, content=out.getvalue(), content_type="image/webp").status_code == 422


def test_image_permissions_versions_limit_and_delete(seller, draft, db):
    """枚数・版・所有者を検証し、削除と版更新を原子的に行い、公開後の変更を拒否する。"""
    stranger = member(seller)
    assert upload(stranger, draft).status_code == 404
    assert upload(TestClient(seller.app), draft).status_code == 401
    first = upload(seller, draft).json()["image"]
    assert upload(seller, draft).status_code == 409
    for version in range(2, 11):
        assert upload(seller, draft, version).status_code == 201
    assert upload(seller, draft, 11).status_code == 409
    assert seller.get(f"/api/v1/listings/{draft['id']}").json()["version"] == 11
    url = first["url"] + "?expectedVersion=11"
    assert stranger.delete(url).status_code == 404
    assert seller.delete(url).json()["version"] == 12
    assert seller.get(first["url"]).status_code == 404
    assert db.scalar(select(func.count()).select_from(ListingImage)) == 9
    publish(seller, draft, 12)
    assert upload(seller, draft, 13).status_code == 409
    second = seller.get(f"/api/v1/listings/{draft['id']}").json()["images"][0]
    assert seller.delete(second["url"] + "?expectedVersion=13").status_code == 409


def test_draft_delete_cascades_images(seller, draft, db):
    """下書きの削除で画像もDB制約に従って削除し、孤立したバイナリを残さない。"""
    assert upload(seller, draft).status_code == 201
    assert seller.delete(f"/api/v1/listings/{draft['id']}").status_code == 204
    assert db.scalar(select(func.count()).select_from(ListingImage)) == 0


def test_concurrent_image_upload_uses_version(seller, draft, db):
    """同じ版での並行アップロードは1件だけを確定し、枚数判定の競合を防ぐ。"""
    def request():
        """同一会員の独立HTTPクライアントから画像変更を競合させる。"""
        client = TestClient(seller.app)
        client.cookies.update(seller.cookies)
        return upload(client, draft).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: request(), range(2)))  # 同じ下書き版への2要求を同時に開始する。
    assert sorted(statuses) == [201, 409]
    assert db.scalar(select(func.count()).select_from(ListingImage)) == 1


def test_watch_idempotency_isolation_and_hidden_items(seller, draft, db):
    """登録・解除の再送を安全に扱い、他会員・非公開商品のデータを返さない。"""
    buyer = member(seller)
    other = member(seller, "other")
    url = f"/api/v1/me/watchlist/{draft['id']}"
    assert buyer.put(url).status_code == 404
    publish(seller, draft)
    assert TestClient(seller.app).put(url).status_code == 401
    assert buyer.get(url).json() == {"watched": False}
    for _ in range(2):
        assert buyer.put(url).status_code == 204
    assert buyer.get(url).json() == {"watched": True}
    assert db.scalar(select(func.count()).select_from(WatchlistItem)) == 1
    assert other.get(url).json() == {"watched": False}
    assert other.get("/api/v1/me/watchlist").json()["items"] == []
    assert buyer.get("/api/v1/me/watchlist").json()["items"][0]["id"] == draft["id"]
    listing = db.get(Listing, draft["id"])
    listing.status = "suspended"
    db.commit()
    assert buyer.get("/api/v1/me/watchlist").json()["items"] == []
    for _ in range(2):
        assert buyer.delete(url).status_code == 204
    assert db.scalar(select(func.count()).select_from(WatchlistItem)) == 0


def test_watch_filters_paging_and_expiry(seller, draft, db):
    """締切後の未確定出品も終了分として扱い、ページ上限と次ページを返す。"""
    publish(seller, draft)
    buyer = member(seller)
    buyer.put(f"/api/v1/me/watchlist/{draft['id']}")
    assert buyer.get("/api/v1/me/watchlist?status=active").json()["items"]
    auction = db.scalar(select(Auction))
    auction.starts_at = utcnow() - timedelta(days=1)
    auction.ends_at = utcnow() - timedelta(seconds=1)
    auction.original_ends_at = auction.ends_at
    db.commit()
    assert buyer.get("/api/v1/me/watchlist?status=active").json()["items"] == []
    assert buyer.get("/api/v1/me/watchlist?status=ended").json()["items"]
    assert buyer.get("/api/v1/me/watchlist?offset=1").json()["items"] == []
    assert buyer.get("/api/v1/me/watchlist?limit=51").status_code == 422


def test_my_bids_only_own_max_and_active(seller, draft, db):
    """複数入札を1商品へ集約し、本人の最高額と高値更新だけを返し、他人の最高額を漏らさない。"""
    publish(seller, draft)
    a, b = member(seller, "A"), member(seller, "B")
    for client, amount in [(a, 500), (a, 600), (b, 700)]:
        assert client.post(f"/api/v1/listings/{draft['id']}/bids", json={"amountYen": amount},
                           headers={"Idempotency-Key": uuid4().hex}).status_code == 201
    response = a.get("/api/v1/me/bids")
    assert response.headers["cache-control"] == "no-store"
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["myMaxAmountYen"] == 600
    assert items[0]["isLeading"] is False
    assert b.get("/api/v1/me/bids").json()["items"][0]["isLeading"] is True
    assert seller.get("/api/v1/me/bids").json()["items"] == []
    auction = db.scalar(select(Auction))
    auction.starts_at = utcnow() - timedelta(days=1)
    auction.ends_at = utcnow() - timedelta(seconds=1)
    auction.original_ends_at = auction.ends_at
    db.commit()
    assert a.get("/api/v1/me/bids").json()["items"] == []


@pytest.mark.parametrize("path", ["/api/v1/me/watchlist", "/api/v1/me/bids"])
def test_personal_lists_require_active_session(seller, db, path):
    """未認証と停止会員を拒否し、本人用の一覧を公開しない。"""
    assert TestClient(seller.app).get(path).status_code == 401
    db.scalar(select(User).where(User.display_name == "seller")).status = "suspended"
    db.commit()
    assert seller.get(path).status_code == 401


def test_watch_paging_and_parallel_registration(seller, draft, db):
    """別商品のページ送りと並行登録を検証し、重複を防いで登録順を維持する。"""
    publish(seller, draft)
    buyer = member(seller)
    def register():
        """本人の別HTTP接続から同じウォッチ登録を送る。"""
        client = TestClient(seller.app)
        client.cookies.update(buyer.cookies)
        return client.put(f"/api/v1/me/watchlist/{draft['id']}").status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        # 同じ商品への登録を同時に送り、両方が冪等成功することを確認する。
        assert list(pool.map(lambda _: register(), range(2))) == [204, 204]
    assert db.scalar(select(func.count()).select_from(WatchlistItem)) == 1
    body = {key: draft[key] for key in ["title", "description", "condition", "shippingPayer", "shippingMethod", "startPriceYen", "durationHours"]}
    body["categoryId"] = draft["category"]["id"]
    second = seller.post("/api/v1/listings", json=body).json()
    publish(seller, second)
    buyer.put(f"/api/v1/me/watchlist/{second['id']}")
    first = buyer.get("/api/v1/me/watchlist?limit=1").json()
    assert first["hasMore"] is True
    assert first["items"][0]["id"] == second["id"]
    last = buyer.get("/api/v1/me/watchlist?limit=1&offset=1").json()
    assert last["hasMore"] is False
    assert last["items"][0]["id"] == draft["id"]


@pytest.mark.parametrize("status", ["suspended", "cancelled"])
def test_my_bids_hides_unavailable_listings(seller, draft, db, status):
    """停止・取り下げ状態の出品を本人の入札一覧にも表示しない。"""
    publish(seller, draft)
    buyer = member(seller)
    assert buyer.post(f"/api/v1/listings/{draft['id']}/bids", json={"amountYen": 500},
                      headers={"Idempotency-Key": uuid4().hex}).status_code == 201
    db.get(Listing, draft["id"]).status = status
    db.commit()
    assert buyer.get("/api/v1/me/bids").json()["items"] == []


def test_discovery_migration_roundtrip_preserves_members(tmp_path):
    """0004のDBへ追加・復旧・再追加しても既存会員が残ることを別の一時SQLiteで確認する。"""
    path = tmp_path / "migration.sqlite3"
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{path}"}
    def migrate(direction, revision):
        """別プロセスで対象DBだけにAlembicを実行し、アプリDBから隔離する。"""
        subprocess.run([sys.executable, "-m", "alembic", direction, revision], env=env,
                       capture_output=True, check=True)
    migrate("upgrade", "0004")
    with sqlite3.connect(path) as connection:
        connection.execute("INSERT INTO users(id,display_name,status,role,created_at,updated_at) VALUES(1,'preserved','active','member',CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)")
    migrate("upgrade", "head")
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT display_name FROM users WHERE id=1").fetchone()[0] == "preserved"
        assert connection.execute("SELECT count(*) FROM listing_images").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM watchlist_items").fetchone()[0] == 0
    migrate("downgrade", "0004")
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT display_name FROM users WHERE id=1").fetchone()[0] == "preserved"
        assert connection.execute("SELECT count(*) FROM sqlite_master WHERE name IN ('listing_images','watchlist_items')").fetchone()[0] == 0
    migrate("upgrade", "head")
    with sqlite3.connect(path) as connection:
        assert connection.execute("SELECT display_name FROM users WHERE id=1").fetchone()[0] == "preserved"

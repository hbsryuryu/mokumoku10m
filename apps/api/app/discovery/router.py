"""商品画像・ウォッチ・入札中一覧のAPI。権限はアプリのセッションで確認する。"""

import warnings
from io import BytesIO
from typing import Literal

from fastapi import APIRouter, Depends, Query, Request, Response
from PIL import Image, ImageOps, UnidentifiedImageError
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session as DbSession
from starlette.concurrency import run_in_threadpool

from app.auth.deps import get_current_user, get_optional_user
from app.db import get_db, utcnow
from app.errors import ApiError, listing_not_found
from app.listings import service
from app.listings.schemas import ImageOut, ListingPage, ListingSummary
from app.models import Auction, Bid, Listing, ListingImage, User, WatchlistItem
from app.schemas import ApiModel

router = APIRouter(prefix="/api/v1", tags=["discovery"])
MAX_BYTES = 5 * 1024 * 1024
MAX_IMAGES = 10
MAX_PIXELS = 20_000_000


def normalize_image(content: bytes) -> tuple[bytes, int, int]:
    """実体を検証し、向きを補正・縮小したメタデータなしJPEGへ変換する。SVG・動画・多フレームは拒否する。"""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(content), formats=["JPEG", "PNG", "WEBP"]) as source:
                if source.width * source.height > MAX_PIXELS or getattr(source, "n_frames", 1) != 1:
                    raise ValueError("dimensions or frames")
                source.verify()
            with Image.open(BytesIO(content), formats=["JPEG", "PNG", "WEBP"]) as source:
                source.load()
                corrected = ImageOps.exif_transpose(source)
                corrected.thumbnail((1600, 1600))
                # 新しいキャンバスへ貼り付け、EXIF・位置情報・コメントを引き継がない。
                rgba = corrected.convert("RGBA")
                clean = Image.new("RGB", rgba.size, "white")
                clean.paste(rgba, mask=rgba.getchannel("A"))
                result = BytesIO()
                clean.save(result, format="JPEG", quality=85)
                data = result.getvalue()
                if len(data) > MAX_BYTES:
                    raise ValueError("encoded size")
                return data, clean.width, clean.height
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError,
            Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise ApiError(422, "INVALID_IMAGE", "JPEG・PNG・WebPの静止画像（2,000万画素以内）を選んでください") from exc


@router.post("/listings/{listing_id}/images", status_code=201)
async def upload_image(
    listing_id: int, request: Request,
    expected_version: int = Query(..., alias="expectedVersion", ge=1),
    user: User = Depends(get_current_user), db: DbSession = Depends(get_db),
):
    """本人の下書きに検証済み画像を追加する。受信量を制限し、版更新と画像保存を同時にcommitする。"""
    listing = service.get_own_listing(db, listing_id, user)
    if listing.status != "draft":
        raise service.not_editable(listing.status)
    if request.headers.get("content-type", "").split(";")[0] not in {"image/jpeg", "image/png", "image/webp"}:
        raise ApiError(415, "IMAGE_TYPE_NOT_SUPPORTED", "JPEG・PNG・WebPを選んでください")
    content = bytearray()
    async for chunk in request.stream():
        if len(content) + len(chunk) > MAX_BYTES:
            raise ApiError(413, "IMAGE_TOO_LARGE", "画像は1枚5MiB以内にしてください")
        content.extend(chunk)
    data, width, height = await run_in_threadpool(normalize_image, bytes(content))
    # 先に条件付きUPDATEを取得し、並行アップロード・公開と枚数上限の判定を直列化する。
    service._apply_versioned_update(db, listing, expected_version, "draft", {})
    count = db.scalar(select(func.count()).select_from(ListingImage).where(ListingImage.listing_id == listing_id))
    if count >= MAX_IMAGES:
        db.rollback()
        raise ApiError(409, "IMAGE_LIMIT", "画像は10枚までです")
    image = ListingImage(listing_id=listing_id, data=data, width=width, height=height, byte_size=len(data))
    db.add(image)
    db.commit()
    return {"image": image_out(image), "version": expected_version + 1}


def image_out(image: ListingImage) -> ImageOut:
    """画像のバイナリをJSONへ含めず、認可付き取得URLと表示寸法を返す。"""
    return ImageOut(id=image.id, url=f"/api/v1/listings/{image.listing_id}/images/{image.id}", width=image.width, height=image.height)


@router.get("/listings/{listing_id}/images/{image_id}")
def read_image(listing_id: int, image_id: int, viewer: User | None = Depends(get_optional_user), db: DbSession = Depends(get_db)):
    """出品の閲覧権限がある場合だけ画像を返す。下書き・非公開画像の共有キャッシュを防ぐ。"""
    service.get_visible_listing(db, listing_id, viewer)
    image = db.get(ListingImage, image_id)
    if image is None or image.listing_id != listing_id:
        raise listing_not_found()
    return Response(image.data, media_type="image/jpeg", headers={
        "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
    })


@router.delete("/listings/{listing_id}/images/{image_id}")
def delete_image(listing_id: int, image_id: int,
                 expected_version: int = Query(..., alias="expectedVersion", ge=1),
                 user: User = Depends(get_current_user), db: DbSession = Depends(get_db)):
    """本人の下書き画像だけを削除し、同じトランザクションで版を増やす。公開後は拒否する。"""
    listing = service.get_own_listing(db, listing_id, user)
    image = db.get(ListingImage, image_id)
    if image is None or image.listing_id != listing_id:
        raise listing_not_found()
    service._apply_versioned_update(db, listing, expected_version, "draft", {})
    db.delete(image)
    db.commit()
    return {"version": expected_version + 1}


@router.get("/me/watchlist/{listing_id}")
def watch_status(listing_id: int, user: User = Depends(get_current_user), db: DbSession = Depends(get_db)):
    """閲覧可能な出品について、本人のウォッチ登録有無だけを返す。"""
    service.get_visible_listing(db, listing_id, user)
    row = db.scalar(select(WatchlistItem.id).where(WatchlistItem.user_id == user.id, WatchlistItem.listing_id == listing_id))
    return Response(content='{"watched":' + ("true" if row is not None else "false") + '}', media_type="application/json", headers={"Cache-Control": "no-store"})


@router.put("/me/watchlist/{listing_id}", status_code=204)
def add_watch(listing_id: int, user: User = Depends(get_current_user), db: DbSession = Depends(get_db)):
    """公開出品を本人のウォッチへ冪等に登録する。並行要求も複合一意制約で重複を防ぐ。"""
    listing = service.get_visible_listing(db, listing_id, user)
    if listing.status not in service.PUBLIC_STATUSES:
        raise listing_not_found()
    try:
        with db.begin_nested():
            db.add(WatchlistItem(user_id=user.id, listing_id=listing_id))
            db.flush()
    except IntegrityError:
        # 一意制約以外の失敗を成功扱いにしない。
        if db.scalar(select(WatchlistItem.id).where(WatchlistItem.user_id == user.id, WatchlistItem.listing_id == listing_id)) is None:
            raise
    db.commit()
    return Response(status_code=204)


@router.delete("/me/watchlist/{listing_id}", status_code=204)
def remove_watch(listing_id: int, user: User = Depends(get_current_user), db: DbSession = Depends(get_db)):
    """非公開化された出品も含め、本人のウォッチだけを冪等に解除する。"""
    db.execute(delete(WatchlistItem).where(WatchlistItem.user_id == user.id, WatchlistItem.listing_id == listing_id))
    db.commit()
    return Response(status_code=204)


@router.get("/me/watchlist", response_model=ListingPage)
def watchlist(response: Response, filter_by: Literal["all", "active", "ended"] = Query("all", alias="status"),
              limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0, le=10000),
              user: User = Depends(get_current_user), db: DbSession = Depends(get_db)):
    """本人のウォッチを新しい登録順で返す。非公開出品を除き、締切時刻による絞り込みを行う。"""
    response.headers["Cache-Control"] = "no-store"
    query = service._with_relations(select(Listing)).join(WatchlistItem).join(Auction).where(
        WatchlistItem.user_id == user.id, Listing.status.in_(service.PUBLIC_STATUSES),
        Auction.status.in_(("active", "ended")),
    )
    if filter_by == "active":
        query = query.where(Auction.status == "active", Auction.ends_at > utcnow())
    elif filter_by == "ended":
        query = query.where((Auction.status == "ended") | (Auction.ends_at <= utcnow()))
    rows = list(db.scalars(query.order_by(WatchlistItem.id.desc()).limit(limit + 1).offset(offset)).unique())
    return ListingPage(items=[service.to_summary(item) for item in rows[:limit]], limit=limit, offset=offset, has_more=len(rows) > limit)


class MyBidOut(ApiModel):
    listing: ListingSummary
    my_max_amount_yen: int
    is_leading: bool


class MyBidPage(ApiModel):
    items: list[MyBidOut]
    limit: int
    offset: int
    has_more: bool


@router.get("/me/bids", response_model=MyBidPage)
def my_bids(response: Response, limit: int = Query(20, ge=1, le=50), offset: int = Query(0, ge=0, le=10000),
            user: User = Depends(get_current_user), db: DbSession = Depends(get_db)):
    """本人が入札した開催中の商品を締切順で返す。最高入札額は本人の値だけを集約し、他人の上限を漏らさない。"""
    response.headers["Cache-Control"] = "no-store"
    own = select(Bid.auction_id, func.max(Bid.max_amount).label("maximum")).where(Bid.bidder_id == user.id).group_by(Bid.auction_id).subquery()
    query = service._with_relations(select(Listing, own.c.maximum).select_from(Listing)).join(Auction, Auction.listing_id == Listing.id).join(own, own.c.auction_id == Auction.id).where(
        Listing.status == "published", Auction.status == "active", Auction.ends_at > utcnow(),
    ).order_by(Auction.ends_at, Listing.id).limit(limit + 1).offset(offset)
    rows = db.execute(query).unique().all()
    return MyBidPage(items=[MyBidOut(listing=service.to_summary(item), my_max_amount_yen=maximum,
                                    is_leading=item.auction.highest_bidder_id == user.id) for item, maximum in rows[:limit]],
                     limit=limit, offset=offset, has_more=len(rows) > limit)

"""すべてのモデルを読み込む。Alembic はここを import して metadata を集める。"""

from app.models.bid import Bid, BidRequest
from app.models.discovery import ListingImage, WatchlistItem
from app.models.listing import Auction, Category, Listing
from app.models.oauth import OAuthAttempt
from app.models.order import Order
from app.models.user import AuthIdentity, Session, User

__all__ = [
    "Auction",
    "AuthIdentity",
    "Bid",
    "BidRequest",
    "Category",
    "Listing",
    "ListingImage",
    "WatchlistItem",
    "Order",
    "OAuthAttempt",
    "Session",
    "User",
]

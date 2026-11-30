from datetime import timedelta

from app.extensions.parsers.base import BaseFeed
from app.extensions.parsers.exceptions import FeedUnavailable
from app.serializers.feed import Item
from app.services.steam import SteamStore, SteamWishlist


class SteamWishlistFeed(BaseFeed):
    _cache_storage_time = timedelta(hours=3)

    async def _parse_items(self) -> list[Item]:
        try:
            wishlist = SteamWishlist.from_url(self.feed.url)
        except ValueError as exc:
            raise FeedUnavailable(self.feed.url, str(exc)) from exc
        self.data["steam_wishlist"] = await SteamStore().observe(wishlist)
        return []

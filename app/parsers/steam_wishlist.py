from datetime import timedelta
from typing import override

from app.extensions.parsers.base import BaseFeed
from app.extensions.parsers.exceptions import FeedUnavailable
from app.serializers.feed import FeedResult, Item
from app.services.steam import SteamStore, SteamWishlist


class SteamWishlistFeed(BaseFeed):
    empty_result_delay = timedelta(hours=3)
    success_result_delay = timedelta(hours=3)

    @override
    async def _parse_items(self) -> list[Item]:
        try:
            wishlist = SteamWishlist.from_url(self.feed.url)
        except ValueError as exc:
            raise FeedUnavailable(
                "https://store.steampowered.com/wishlist/", str(exc)
            ) from exc
        self.data["steam_wishlist"] = await SteamStore().observe(wishlist)
        return []

    @override
    def build_result(self, items: list[Item]) -> FeedResult:
        return FeedResult(items=items, steam_wishlist=self.data["steam_wishlist"])

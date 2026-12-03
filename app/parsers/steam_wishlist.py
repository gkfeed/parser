from datetime import timedelta
from typing import override

from app.extensions.parsers.base import BaseFeed
from app.extensions.parsers.exceptions import FeedUnavailable
from app.serializers.feed import Feed, FeedResult, Item
from app.serializers.steam import SteamWishlistObservation
from app.services.steam import SteamStore, SteamWishlist


class SteamWishlistFeed(BaseFeed):
    empty_result_delay = timedelta(hours=3)
    success_result_delay = timedelta(hours=3)

    def __init__(self, feed: Feed) -> None:
        super().__init__(feed)
        self._observation: SteamWishlistObservation | None = None

    @override
    async def _parse_items(self) -> list[Item]:
        try:
            wishlist = SteamWishlist.from_url(self.feed.url)
        except ValueError as exc:
            raise FeedUnavailable(
                "https://store.steampowered.com/wishlist/", str(exc)
            ) from exc
        self._observation = await SteamStore().observe(wishlist)
        return []

    @override
    def build_result(self, items: list[Item]) -> FeedResult:
        if self._observation is None:
            raise RuntimeError("Steam wishlist has not been observed")
        return FeedResult(
            items=items, retry_at=self.retry_at, steam_wishlist=self._observation
        )

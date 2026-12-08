import json
from datetime import UTC, datetime, timedelta
from html import escape
from typing import override

from app.extensions.parsers.exceptions import FeedUnavailable
from app.extensions.parsers.hash import ItemsHashExtension
from app.serializers.feed import Item
from app.services.hash import HashService
from app.services.steam import SteamDeal, SteamStore, SteamWishlist


class SteamWishlistFeed(ItemsHashExtension):
    empty_result_delay = success_result_delay = timedelta(hours=3)

    @override
    async def _parse_items(self) -> list[Item]:
        try:
            wishlist = SteamWishlist.from_url(self.feed.url)
        except ValueError as exc:
            raise FeedUnavailable(
                "https://store.steampowered.com/wishlist/", str(exc)
            ) from exc
        deals = await SteamStore().discounts(wishlist)
        now = datetime.now(UTC)
        return [
            _deal_item(deal, wishlist.country, now)
            for deal in deals
            if deal.ends_at is None or deal.ends_at > now
        ]


def _deal_item(deal: SteamDeal, country: str, now: datetime) -> Item:
    price = deal.price
    ends_at = deal.ends_at.astimezone(UTC).isoformat() if deal.ends_at else None
    week_start = (now.date() - timedelta(days=now.weekday())).isoformat()
    identity = json.dumps([deal.app_id, country, week_start])
    # The repository also deduplicates stored items by title, link, and text.
    text = (
        f"{escape(price.final_formatted)} ({price.currency}), "
        f"was {escape(price.initial_formatted)} · {country} · Week of {week_start} UTC"
    )
    if ends_at:
        text += f" · Ends {ends_at}"
    return Item(
        title=f"{deal.name} · Steam −{price.discount_percent}%",
        text=text,
        date=now,
        link=f"https://store.steampowered.com/app/{deal.app_id}/",
        hash=HashService.hash_str(identity),
    )

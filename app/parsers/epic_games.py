import json
from datetime import UTC, datetime, timedelta
from html import escape
from typing import override

from app.extensions.parsers.cache import CacheFeedExtension
from app.extensions.parsers.hash import ItemsHashExtension
from app.extensions.parsers.http import HttpParserExtension
from app.serializers.feed import Item
from app.services.epic_games import EpicGamesClient
from app.services.hash import HashService


class EpicFreeGamesFeed(ItemsHashExtension, HttpParserExtension, CacheFeedExtension):
    _cache_storage_time = timedelta(minutes=15)
    _cache_storage_time_if_success = timedelta(minutes=15)

    @override
    def _validate_html(self, url: str, html: bytes) -> None:
        EpicGamesClient.parse(html)

    @override
    async def _parse_items(self) -> list[Item]:
        offers = EpicGamesClient.parse(await self.get_html(EpicGamesClient.url))
        now = datetime.now(UTC)
        items: dict[str, Item] = {}
        for offer in offers:
            for promotion in EpicGamesClient.current_promotions(offer, now):
                start = promotion.startDate.astimezone(UTC).isoformat()
                end = promotion.endDate.astimezone(UTC).isoformat()
                identity = json.dumps([offer.namespace, offer.id, start])
                item_hash = HashService.hash_str(identity)
                items[item_hash] = Item(
                    title=offer.title,
                    text=f"Free from {escape(start)} until {escape(end)}",
                    date=promotion.startDate,
                    link=offer.store_url(),
                    hash=item_hash,
                )
        return list(items.values())

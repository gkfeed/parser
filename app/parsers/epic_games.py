import json
from datetime import UTC, datetime, timedelta
from typing import override

from app.extensions.parsers.hash import ItemsHashExtension
from app.extensions.parsers.http import HttpParserExtension
from app.serializers.feed import Item
from app.services.epic_games import EpicGamesClient
from app.services.hash import HashService


class EpicFreeGamesFeed(ItemsHashExtension, HttpParserExtension):
    empty_result_delay = success_result_delay = timedelta(hours=12)

    @override
    def _validate_html(self, url: str, html: bytes) -> None:
        EpicGamesClient.parse(html)

    @override
    async def _parse_items(self) -> list[Item]:
        offers = EpicGamesClient.parse(await self.get_html(EpicGamesClient.url))
        now = datetime.now(UTC)
        items: dict[str, Item] = {}
        for offer in offers:
            for promotion in offer.current_promotions(now):
                start = promotion.startDate.astimezone(UTC).isoformat()
                end = promotion.endDate.astimezone(UTC).isoformat()
                identity = json.dumps([offer.namespace, offer.id, start])
                item_hash = HashService.hash_str(identity)
                items[item_hash] = Item(
                    title=offer.title,
                    text=f"Free from {start} until {end}",
                    date=promotion.startDate,
                    link=offer.store_url(),
                    hash=item_hash,
                )
        return list(items.values())

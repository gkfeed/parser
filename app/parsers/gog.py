from datetime import UTC, datetime, timedelta
from typing import override

from app.extensions.parsers.http import HttpParserExtension
from app.serializers.feed import Item
from app.services.gog import GogClient
from app.services.hash import HashService
from app.utils.datetime import constant_datetime


class GogFreeFeed(HttpParserExtension):
    _cache_storage_time = timedelta(minutes=30)
    _cache_storage_time_if_success = _cache_storage_time

    @override
    async def _parse_items(self) -> list[Item]:
        gog = GogClient(self.get_html)
        items: dict[str, Item] = {}
        async for product in gog.catalog_products():
            if product.id in items or product.state != "default":
                continue
            if product.current_price != 0 or product.regular_price <= 0:
                continue

            end = await gog.promotion_end(product.link)
            if end is not None and end <= datetime.now(UTC):
                continue
            deadline = end.isoformat() if end is not None else "unknown"
            items[product.id] = Item(
                title=product.title,
                link=product.link,
                text=f"Offer ends: {deadline}" if end else "Offer end date unknown",
                date=constant_datetime,
                hash=HashService.hash_str(f"gog:{product.id}:{deadline}"),
            )
        return list(items.values())

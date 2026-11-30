import json
import re
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import override
from urllib.parse import urlsplit

from app.extensions.parsers.hash import ItemsHashExtension
from app.extensions.parsers.http import HttpParserExtension
from app.serializers.feed import Item
from app.services.hash import HashService
from app.utils.datetime import constant_datetime


class GogFreeFeed(ItemsHashExtension, HttpParserExtension):
    _cache_storage_time = timedelta(minutes=30)
    _cache_storage_time_if_success = timedelta(minutes=30)
    _catalog = (
        "https://catalog.gog.com/v1/catalog?limit=100&order=asc%3Atitle"
        "&price=between%3A0%2C0&discounted=eq%3Atrue"
        "&productType=in%3Agame%2Cpack&countryCode=US&locale=en-US"
        "&currencyCode=USD&page="
    )
    _end_pattern = re.compile(
        r"window\.productcardData\.cardProductPromoEndDate\s*=\s*(\{[^}]+\}|null)"
    )

    @override
    async def _parse_items(self) -> list[Item]:
        items: list[Item] = []
        seen: set[str] = set()
        page = 1
        while True:
            payload = json.loads(await self.get_html(self._catalog + str(page)))
            if not isinstance(payload, dict) or not isinstance(
                payload.get("products"), list
            ):
                raise ValueError("Invalid GOG catalog response")  # noqa: TRY004
            pages = payload.get("pages")
            if not isinstance(pages, int) or isinstance(pages, bool) or pages < 0:
                raise ValueError("Invalid GOG catalog page count")
            products = payload["products"]
            if pages and not products:
                raise ValueError("Missing GOG catalog products")
            for product in products:
                item = await self._item(product)
                if item is not None and item.hash not in seen:
                    seen.add(item.hash or "")
                    items.append(item)
            if page >= pages:
                return items
            page += 1

    async def _item(self, product: dict) -> Item | None:
        if not isinstance(product, dict) or not isinstance(product.get("price"), dict):
            raise ValueError("Invalid GOG product price")  # noqa: TRY004
        price = product["price"]
        try:
            final = Decimal(price["finalMoney"]["amount"])
            base = Decimal(price["baseMoney"]["amount"])
        except (KeyError, TypeError, InvalidOperation) as exc:
            raise ValueError("Invalid GOG product price") from exc
        if not final.is_finite() or not base.is_finite():
            raise ValueError("Invalid GOG product price")
        if final != 0 or base <= 0 or product.get("productState") != "default":
            return None
        title, link, product_id = (
            product.get("title"),
            product.get("storeLink"),
            product.get("id"),
        )
        if not isinstance(title, str) or not title.strip():
            raise ValueError("Missing GOG product identity")
        if not isinstance(link, str) or not link.strip():
            raise ValueError("Missing GOG product identity")
        if not isinstance(product_id, str) or not product_id.strip():
            raise ValueError("Missing GOG product identity")
        parsed_link = urlsplit(link)
        if (
            parsed_link.scheme != "https"
            or parsed_link.netloc != "www.gog.com"
            or not parsed_link.path.startswith("/en/game/")
        ):
            raise ValueError("Invalid GOG store link")
        html = (await self.get_html(link)).decode("utf-8")
        if "window.productcardData = {" not in html:
            raise ValueError("Invalid GOG product page")
        match = self._end_pattern.search(html)
        end = None
        if match and match.group(1) != "null":
            data = json.loads(match.group(1))
            try:
                end = datetime.fromisoformat(
                    data["date"] + data["timezone"]
                ).astimezone(UTC)
            except (KeyError, TypeError, ValueError) as exc:
                raise ValueError("Invalid GOG promotion end date") from exc
        if end is not None and end <= datetime.now(UTC):
            return None
        end_text = end.isoformat() if end else "unknown"
        return Item(
            title=title,
            link=link,
            text=f"Offer ends: {end_text}" if end else "Offer end date unknown",
            date=constant_datetime,
            hash=HashService.hash_str(f"gog:{product_id}:{end_text}"),
        )

import json
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, override

from pydantic import AliasPath, BaseModel, Field, StringConstraints

from app.extensions.parsers.http import HttpParserExtension
from app.serializers.feed import Item
from app.services.hash import HashService
from app.utils.datetime import constant_datetime

NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _CatalogProduct(BaseModel):
    id: NonEmptyString
    title: NonEmptyString
    link: NonEmptyString = Field(alias="storeLink")
    state: str = Field(alias="productState")
    current_price: Decimal = Field(
        validation_alias=AliasPath("price", "finalMoney", "amount")
    )
    regular_price: Decimal = Field(
        validation_alias=AliasPath("price", "baseMoney", "amount")
    )


class _CatalogPage(BaseModel):
    pages: int = Field(ge=0, strict=True)
    products: list[_CatalogProduct]


class GogFreeFeed(HttpParserExtension):
    _cache_storage_time = timedelta(minutes=30)
    _cache_storage_time_if_success = _cache_storage_time
    _catalog = (
        "https://catalog.gog.com/v1/catalog?limit=100&order=asc%3Atitle"
        "&price=between%3A0%2C0&discounted=eq%3Atrue"
        "&productType=in%3Agame%2Cpack&countryCode=US&locale=en-US"
        "&currencyCode=USD&page="
    )
    _product_url_prefix = "https://www.gog.com/en/game/"
    _end_pattern = re.compile(
        rb"window\.productcardData\.cardProductPromoEndDate\s*=\s*(\{[^}]+\})"
    )

    @override
    async def _parse_items(self) -> list[Item]:
        items: dict[str, Item] = {}
        async for product in self._catalog_products():
            if product.id in items or product.state != "default":
                continue
            if product.current_price != 0 or product.regular_price <= 0:
                continue

            end = await self._promotion_end(product.link)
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

    async def _catalog_products(self) -> AsyncIterator[_CatalogProduct]:
        page = 1
        while True:
            catalog = _CatalogPage.model_validate_json(
                await self.get_html(f"{self._catalog}{page}")
            )
            if catalog.pages and not catalog.products:
                raise ValueError("Missing GOG catalog products")
            for product in catalog.products:
                yield product
            if page >= catalog.pages:
                return
            page += 1

    async def _promotion_end(self, link: str) -> datetime | None:
        if (
            not link.startswith(self._product_url_prefix)
            or link == self._product_url_prefix
        ):
            raise ValueError("Invalid GOG store link")
        html = await self.get_html(link)
        if b"window.productcardData = {" not in html:
            raise ValueError("Invalid GOG product page")
        match = self._end_pattern.search(html)
        if match is None:
            return None

        deadline = json.loads(match[1])
        end = datetime.fromisoformat(deadline["date"] + deadline["timezone"])
        if end.tzinfo is None:
            raise ValueError("Missing GOG promotion time zone")
        return end.astimezone(UTC)

import json
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated

from pydantic import AliasPath, BaseModel, Field, StringConstraints

_NonEmptyString = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _CatalogProduct(BaseModel):
    id: _NonEmptyString
    title: _NonEmptyString
    link: _NonEmptyString = Field(
        alias="storeLink", pattern=r"^https://www\.gog\.com/en/game/.+"
    )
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


class GogClient:
    _catalog_url = (
        "https://catalog.gog.com/v1/catalog?limit=100&order=asc%3Atitle"
        "&price=between%3A0%2C0&discounted=eq%3Atrue"
        "&productType=in%3Agame%2Cpack&countryCode=US&locale=en-US"
        "&currencyCode=USD&page="
    )
    _end_pattern = re.compile(
        rb"window\.productcardData\.cardProductPromoEndDate\s*=\s*(\{[^}]+\})"
    )

    def __init__(self, fetch: Callable[[str], Awaitable[bytes]]) -> None:
        self._fetch = fetch

    async def catalog_products(self) -> AsyncIterator[_CatalogProduct]:
        page = 1
        while True:
            catalog = _CatalogPage.model_validate_json(
                await self._fetch(f"{self._catalog_url}{page}")
            )
            if catalog.pages and not catalog.products:
                raise ValueError("Missing GOG catalog products")
            for product in catalog.products:
                yield product
            if page >= catalog.pages:
                return
            page += 1

    async def promotion_end(self, link: str) -> datetime | None:
        html = await self._fetch(link)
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

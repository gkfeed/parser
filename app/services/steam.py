import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import datetime
from itertools import batched
from typing import Self
from urllib.parse import parse_qs, urlencode, urlsplit

from pydantic import AwareDatetime, BaseModel, Field, TypeAdapter, model_validator

from app.extensions.parsers.exceptions import FeedUnavailable
from app.services.http import HttpRequestError, HttpService

_WISHLIST_URL = "https://api.steampowered.com/IWishlistService/GetWishlist/v1/"
_SHARED_WISHLIST_URL = (
    "https://api.steampowered.com/IWishlistService/GetWishlistSortedFiltered/v1/"
)
_STORE_URL = "https://store.steampowered.com/api/appdetails"
_STORE_ITEMS_URL = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/"
_BATCH_SIZE = 40


@dataclass(frozen=True)
class SteamWishlist:
    steam_id: str
    country: str
    share_token: str | None = field(default=None, repr=False)

    @classmethod
    def from_url(cls, url: str) -> "SteamWishlist":
        source = urlsplit(url)
        if source.scheme != "https" or source.netloc not in {
            "steamcommunity.com",
            "store.steampowered.com",
        }:
            raise ValueError("Expected a Steam profile or wishlist URL")
        pattern = r"/profiles/([0-9]{17})(?:/wishlist)?/?"
        if source.netloc == "store.steampowered.com":
            pattern = r"/wishlist/profiles/([0-9]{17})/?"
        match = re.fullmatch(pattern, source.path)
        if not match:
            raise ValueError("Expected a Steam profile URL with a numeric Steam ID")
        params = parse_qs(source.query, keep_blank_values=True)
        country, *extra = params.get("cc", ["US"])
        if extra or not re.fullmatch(r"[A-Za-z]{2}", country):
            raise ValueError("Expected a two-letter Steam store country in cc")
        tokens = params.get("st", [])
        token = tokens[0] if tokens else None
        if token is not None and (
            source.netloc != "store.steampowered.com"
            or len(tokens) != 1
            or not re.fullmatch(r"[1-9][0-9]{0,19}", token)
            or int(token) >= 2**64
        ):
            raise ValueError("Invalid Steam wishlist share link")
        return cls(steam_id=match[1], country=country.upper(), share_token=token)

    @property
    def url(self) -> str:
        return f"https://store.steampowered.com/wishlist/profiles/{self.steam_id}/"


class _WishlistItem(BaseModel):
    appid: int = Field(gt=0, le=4294967295, strict=True)


class _WishlistResponse(BaseModel):
    items: list[_WishlistItem] = Field(default_factory=list)


class SteamPrice(BaseModel):
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    initial: int = Field(ge=0, strict=True)
    final: int = Field(ge=0, strict=True)
    discount_percent: int = Field(ge=0, le=100, strict=True)
    initial_formatted: str
    final_formatted: str = Field(min_length=1)

    @model_validator(mode="after")
    def check_amounts(self) -> Self:
        if self.final > self.initial or (
            self.discount_percent and self.final == self.initial
        ):
            raise ValueError("Inconsistent Steam price")
        return self


@dataclass(frozen=True)
class SteamDeal:
    app_id: int
    name: str
    price: SteamPrice
    ends_at: datetime | None


class _PriceData(BaseModel):
    price_overview: SteamPrice | None = None


class _PriceEntry(BaseModel):
    success: bool = Field(strict=True)
    data: _PriceData | tuple[()] | None = None

    @property
    def active_discount(self) -> SteamPrice | None:
        if not self.success or not isinstance(self.data, _PriceData):
            return None
        price = self.data.price_overview
        return price if price and price.discount_percent else None


class _Discount(BaseModel):
    discount_end_date: AwareDatetime | None = None


class _PurchaseOption(BaseModel):
    final_price_in_cents: int | None = None
    discount_pct: int = 0
    active_discounts: list[_Discount] = Field(default_factory=list)

    def discount_end(self, price: SteamPrice) -> datetime | None:
        if (
            self.final_price_in_cents != price.final
            or self.discount_pct != price.discount_percent
        ):
            return None
        return min(
            (
                discount.discount_end_date
                for discount in self.active_discounts
                if discount.discount_end_date is not None
                and discount.discount_end_date.timestamp() > 0
            ),
            default=None,
        )


class _StoreItem(BaseModel):
    id: int
    name: str = Field(max_length=512)
    best_purchase_option: _PurchaseOption | None = None


_PRICE_ENTRIES = TypeAdapter(dict[int, _PriceEntry])
_STORE_ITEMS = TypeAdapter(list[_StoreItem])


class SteamStore:
    async def discounts(self, wishlist: SteamWishlist) -> list[SteamDeal]:
        deals: list[SteamDeal] = []
        for batch in batched(await self._wishlist_ids(wishlist), _BATCH_SIZE):
            deals.extend(await self._fetch_deals(batch, wishlist.country))
        return deals

    async def _wishlist_ids(self, wishlist: SteamWishlist) -> list[int]:
        result, data = await self._request_wishlist(wishlist)
        if result == "15" or (wishlist.share_token is not None and result == "27"):
            reason = (
                "Steam wishlist share link is invalid or revoked"
                if wishlist.share_token is not None
                else "Steam wishlist is not public or unavailable"
            )
            raise FeedUnavailable(wishlist.url, reason)
        if result != "1":
            raise ValueError(f"Unexpected Steam wishlist result: {result}")
        wishlist_data = _WishlistResponse.model_validate(data["response"])
        return list(dict.fromkeys(item.appid for item in wishlist_data.items))

    async def _request_wishlist(
        self, wishlist: SteamWishlist
    ) -> tuple[str | None, dict]:
        if wishlist.share_token is None:
            return await self._get_json(
                f"{_WISHLIST_URL}?{urlencode({'steamid': wishlist.steam_id})}"
            )

        request = {
            "steamid": wishlist.steam_id,
            "share_token": wishlist.share_token,
            "context": {"country_code": wishlist.country, "language": "english"},
            "data_request": {},
        }
        query = urlencode({"input_json": json.dumps(request, separators=(",", ":"))})
        try:
            return await self._get_json(f"{_SHARED_WISHLIST_URL}?{query}")
        except HttpRequestError as exc:
            # HTTP client exceptions may contain the full request URL.
            raise HttpRequestError(
                "Steam shared wishlist request failed", status=exc.status
            ) from None

    async def _fetch_deals(
        self, app_ids: tuple[int, ...], country: str
    ) -> list[SteamDeal]:
        params = {
            "appids": ",".join(map(str, app_ids)),
            "cc": country.lower(),
            "filters": "price_overview",
        }
        _, data = await self._get_json(f"{_STORE_URL}?{urlencode(params)}")
        entries = _PRICE_ENTRIES.validate_python(data)
        discounted = {
            app_id: price
            for app_id in app_ids
            if (price := entries[app_id].active_discount) is not None
        }
        if not discounted:
            return []
        details = await self._fetch_store_items(list(discounted), country)
        deals = []
        for app_id, price in discounted.items():
            info = details.get(app_id)
            option = info.best_purchase_option if info else None
            deals.append(
                SteamDeal(
                    app_id=app_id,
                    name=(info.name.strip() if info else "") or f"Steam app {app_id}",
                    price=price,
                    ends_at=option.discount_end(price) if option else None,
                )
            )
        return deals

    async def _fetch_store_items(
        self, app_ids: list[int], country: str
    ) -> dict[int, _StoreItem]:
        request = {
            "ids": [{"appid": app_id} for app_id in app_ids],
            "context": {"country_code": country, "language": "english"},
        }
        query = urlencode({"input_json": json.dumps(request, separators=(",", ":"))})
        result, data = await self._get_json(f"{_STORE_ITEMS_URL}?{query}")
        if result != "1":
            raise ValueError(f"Unexpected Steam store result: {result}")
        items = _STORE_ITEMS.validate_python(data["response"]["store_items"])
        return {item.id: item for item in items}

    @staticmethod
    async def _get_json(url: str) -> tuple[str | None, dict]:
        async with asyncio.timeout(15):
            response = await HttpService.get_response(url, max_bytes=4 * 1024 * 1024)
        if response.status != 200:
            raise HttpRequestError(
                f"Steam returned HTTP {response.status}", status=response.status
            )
        data = json.loads(response.content)
        if not isinstance(data, dict):
            raise TypeError("Expected a JSON object from Steam")
        return response.headers.get("x-eresult"), data

import asyncio
import json
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from itertools import batched
from urllib.parse import parse_qs, urlencode, urlsplit

import structlog
from pydantic import BaseModel, Field, TypeAdapter, ValidationError
from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.configs.env import REDIS_HOST
from app.extensions.parsers.exceptions import FeedUnavailable
from app.serializers.steam import SteamOffer, SteamPrice, SteamWishlistObservation
from app.services.http import HttpRequestError, HttpService

logger = structlog.get_logger(__name__)
_WISHLIST_URL = "https://api.steampowered.com/IWishlistService/GetWishlist/v1/"
_SHARED_WISHLIST_URL = (
    "https://api.steampowered.com/IWishlistService/GetWishlistSortedFiltered/v1/"
)
_STORE_URL = "https://store.steampowered.com/api/appdetails"
_NAMES_URL = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/"
_BATCH_SIZE = 40
_OFFER_CACHE_SECONDS = 600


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


class _PriceData(BaseModel):
    price_overview: SteamPrice | None = None


class _PriceEntry(BaseModel):
    success: bool = Field(strict=True)
    data: _PriceData | tuple[()] | None = None


class _StoreItem(BaseModel):
    id: int
    name: str = Field(max_length=512)


_PRICE_ENTRIES = TypeAdapter(dict[int, _PriceEntry])
_STORE_ITEMS = TypeAdapter(list[_StoreItem])


class SteamStore:
    async def observe(self, wishlist: SteamWishlist) -> SteamWishlistObservation:
        observed_at = datetime.now(UTC)
        app_ids = await self._wishlist_ids(wishlist)
        offers: dict[int, SteamOffer | None] = {}
        if app_ids:
            async with Redis(
                host=REDIS_HOST, socket_timeout=2, socket_connect_timeout=2
            ) as cache:
                offers = await self._offers(cache, app_ids, wishlist.country)
        return SteamWishlistObservation(
            country=wishlist.country, observed_at=observed_at, offers=offers
        )

    async def _wishlist_ids(self, wishlist: SteamWishlist) -> list[int]:
        result, data = await self._request_wishlist(wishlist)
        if result == "15" or (wishlist.share_token is not None and result == "27"):
            reason = (
                "Steam wishlist share link is invalid or revoked"
                if wishlist.share_token is not None
                else "Steam wishlist is not public or unavailable"
            )
            raise FeedUnavailable(
                wishlist.url,
                reason,
                retry_at=datetime.now(UTC) + timedelta(hours=6),
            )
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

    async def _offers(
        self, cache: Redis, app_ids: list[int], country: str
    ) -> dict[int, SteamOffer | None]:
        keys = {app_id: f"steam:offer:v1:{country}:{app_id}" for app_id in app_ids}
        offers = await self._cached_offers(cache, keys)
        missing = (app_id for app_id in keys if app_id not in offers)
        for batch in batched(missing, _BATCH_SIZE):
            fetched = await self._fetch_offers(batch, country)
            offers.update(fetched)
            await self._cache_offers(cache, keys, fetched)
        return offers

    @staticmethod
    async def _cached_offers(
        cache: Redis, keys: dict[int, str]
    ) -> dict[int, SteamOffer | None]:
        try:
            cached = await cache.mget(list(keys.values()))
            return {
                app_id: SteamOffer.model_validate_json(value)
                for app_id, value in zip(keys, cached, strict=True)
                if value is not None
            }
        except (RedisError, ValidationError):
            logger.warning("steam_offer_cache_read_failed")
            return {}

    @staticmethod
    async def _cache_offers(
        cache: Redis, keys: dict[int, str], offers: dict[int, SteamOffer | None]
    ) -> None:
        priced = {
            keys[app_id]: offer.model_dump_json()
            for app_id, offer in offers.items()
            if offer is not None
        }
        if not priced:
            return
        try:
            async with cache.pipeline(transaction=False) as pipe:
                for key, value in priced.items():
                    pipe.set(key, value, ex=_OFFER_CACHE_SECONDS)
                await pipe.execute()
        except RedisError:
            logger.warning("steam_offer_cache_write_failed")

    async def _fetch_offers(
        self, app_ids: tuple[int, ...], country: str
    ) -> dict[int, SteamOffer | None]:
        params = {
            "appids": ",".join(map(str, app_ids)),
            "cc": country.lower(),
            "filters": "price_overview",
        }
        _, data = await self._get_json(f"{_STORE_URL}?{urlencode(params)}")
        entries = _PRICE_ENTRIES.validate_python(data)
        offers = {app_id: self._offer(entries[app_id]) for app_id in app_ids}
        discounted = {
            app_id: offer
            for app_id, offer in offers.items()
            if offer and offer.price.discount_percent
        }
        if discounted:
            names = await self._fetch_names(list(discounted), country)
            for app_id, offer in discounted.items():
                offer.name = names.get(app_id)
        return offers

    @staticmethod
    def _offer(entry: _PriceEntry) -> SteamOffer | None:
        if not entry.success or not isinstance(entry.data, _PriceData):
            return None
        if entry.data.price_overview is None:
            return None
        return SteamOffer(price=entry.data.price_overview)

    async def _fetch_names(self, app_ids: list[int], country: str) -> dict[int, str]:
        request = {
            "ids": [{"appid": app_id} for app_id in app_ids],
            "context": {"country_code": country, "language": "english"},
        }
        query = urlencode({"input_json": json.dumps(request, separators=(",", ":"))})
        result, data = await self._get_json(f"{_NAMES_URL}?{query}")
        if result != "1":
            raise ValueError(f"Unexpected Steam store result: {result}")
        items = _STORE_ITEMS.validate_python(data["response"]["store_items"])
        return {item.id: item.name for item in items if item.name.strip()}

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

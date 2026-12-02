import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from typing import override
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Tag

from app.extensions.parsers.exceptions import FeedUnavailable
from app.extensions.parsers.hash import ItemLinkHashExtension
from app.serializers.feed import Item
from app.services.http import HttpRequestError, HttpService
from app.utils.datetime import parse_datetime
from app.utils.html import require_tag, required_attr, required_text

_STORE_HOST = "store.steampowered.com"
_STORE = f"https://{_STORE_HOST}"
_MONTH = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
_RELEASE_DATE = re.compile(
    rf"(?:(?:{_MONTH}) [0-9]{{1,2}}|[0-9]{{1,2}} (?:{_MONTH})), [0-9]{{4}}"
)
_ITEM_KEY = re.compile(r"(App|Sub|Bundle)_([1-9][0-9]*)")
_DATASET = re.compile(r"\bGStoreItemData\.AddStoreItemDataSet\(\s*(?=\{)")
_DATASET_GROUPS = {"App": "rgApps", "Sub": "rgPackages", "Bundle": "rgBundles"}
_NO_DEFAULT_DESCRIPTORS = re.compile(r'"bNoDefaultDescriptors"\s*:\s*true\b')
_TAB = "tab_newreleases_content_trigger"
_TAB_LIST = f'#tab_newreleases_content > .tab_content_items[aria-labelledby="{_TAB}"]'
_TAB_SIZE = 10
_ADULT_CONTENT_DESCRIPTOR = 3


class SteamPopularNewFeed(ItemLinkHashExtension):
    success_result_delay = timedelta(hours=1)

    @override
    async def _parse_items(self) -> list[Item]:
        feed_url = urlsplit(self.feed.url)
        if (
            feed_url.scheme != "https"
            or feed_url.netloc != _STORE_HOST
            or feed_url.path not in ("", "/")
            or feed_url.fragment not in ("", _TAB)
        ):
            raise ValueError("Expected the Steam Store homepage")
        countries = parse_qs(feed_url.query, keep_blank_values=True).get("cc", ["US"])
        if len(countries) != 1 or not re.fullmatch(r"[A-Za-z]{2}", countries[0]):
            raise ValueError("Expected one two-letter Steam country code")
        country = countries[0].upper()

        try:
            async with asyncio.timeout(20):
                response = await HttpService.get_response(
                    f"{_STORE}/?l=english&cc={country}"
                )
        except (HttpRequestError, TimeoutError) as exc:
            raise FeedUnavailable(self.feed.url, "http_request_failed") from exc
        if response.status != 200:
            raise FeedUnavailable(self.feed.url, f"steam_http_{response.status}")

        soup = BeautifulSoup(response.content, "lxml", from_encoding="utf-8")
        config_tag = require_tag(
            soup.select_one("#application_config"), "Steam store config"
        )
        config = json.loads(
            required_attr(config_tag, "data-config", "Steam store config")
        )
        if (
            not isinstance(config, dict)
            or config.get("COUNTRY") != country
            or config.get("LANGUAGE") != "english"
        ):
            raise FeedUnavailable(
                self.feed.url, "unexpected_steam_store_region_or_language"
            )

        observed_at = datetime.now(UTC)
        return [
            _parse_row(row, country, observed_at, kind, item_id)
            for (kind, item_id), row in _popular_rows(soup)
        ]


def _popular_rows(soup: BeautifulSoup) -> list[tuple[tuple[str, str], Tag]]:
    tab = require_tag(soup.select_one(_TAB_LIST), "Steam Popular New Releases list")
    rows = tab.find_all(recursive=False)
    if not rows and tab.get_text(strip=True):
        raise ValueError("Unexpected text in Steam Popular New Releases list")
    candidates: dict[tuple[str, str], Tag] = {}
    for row in rows:
        if (
            not isinstance(row, Tag)
            or row.name != "a"
            or "tab_row_item" not in row.get_attribute_list("class")
        ):
            raise ValueError("Unexpected row in Steam Popular New Releases list")
        key_match = _ITEM_KEY.fullmatch(
            required_attr(row, "data-ds-itemkey", "Steam item key")
        )
        if key_match is None:
            raise ValueError("Invalid Steam item key")
        kind, item_id = key_match.groups()
        candidates.setdefault((kind, item_id), row)
    if not candidates:
        return []

    scripts = [script.get_text() for script in soup.select("script:not([src])")]
    decoder = json.JSONDecoder()
    datasets = [
        decoder.raw_decode(script, match.end())[0]
        for script in scripts
        for match in _DATASET.finditer(script)
    ]
    descriptor_excluded = not any(
        _NO_DEFAULT_DESCRIPTORS.search(script) for script in scripts
    )

    # Steam's signed-out homepage prefers Windows items localized for the page.
    # It fills unused slots with English fallback items, then keeps the page order.
    preferred = []
    fallback = []
    for key in candidates:
        kind, item_id = key
        data = _store_item_data(datasets, kind, item_id)
        if not data.get("os_windows"):
            continue
        if kind != "App":
            preferred.append(key)
            continue
        # A known parent app must be owned to show its add-on on the homepage.
        if data.get("dlc_for_app") or data.get("no_main_cap"):
            continue
        descriptors = data.get("descids", [])
        if descriptor_excluded and _ADULT_CONTENT_DESCRIPTOR in descriptors:
            continue
        if data.get("localized"):
            preferred.append(key)
        elif data.get("localized_english"):
            fallback.append(key)

    selected = set((preferred + fallback)[:_TAB_SIZE])
    return [(key, row) for key, row in candidates.items() if key in selected]


def _store_item_data(datasets: list[dict], kind: str, item_id: str) -> dict:
    parts = []
    for dataset in datasets:
        group = dataset.get(_DATASET_GROUPS[kind])
        if isinstance(group, dict) and item_id in group:
            parts.append(group[item_id])
    if not parts or any(not isinstance(part, dict) for part in parts):
        raise ValueError(f"Missing Steam store metadata for {kind}_{item_id}")

    data: dict = {}
    # Steam keeps the first truthy value across datasets. Arrays are truthy in JavaScript.
    for part in reversed(parts):
        data.update(
            {
                field: value
                for field, value in part.items()
                if value or isinstance(value, (list, dict))
            }
        )
    return data


def _parse_row(
    row: Tag, country: str, observed_at: datetime, kind: str, item_id: str
) -> Item:
    title = require_tag(row.select_one(".tab_item_title"), "Steam title")

    return Item(
        title=required_text(title, "Steam title"),
        link=f"{_STORE}/{kind.lower()}/{item_id}/",
        date=_release_date(row) or observed_at,
        text=_price_text(row, country),
    )


def _release_date(row: Tag) -> datetime | None:
    date_tag = row.select_one(".tab_item_release_date")
    if date_tag is None:
        return None
    released = date_tag.get_text(strip=True).removeprefix("Released: ")
    if not _RELEASE_DATE.fullmatch(released):
        return None
    try:
        return parse_datetime(released)
    except ValueError:
        return None


def _price_text(row: Tag, country: str) -> str:
    price = row.select_one(".tab_item_purchase .discount_final_price")
    if price is None or not (formatted := price.get_text(" ", strip=True)):
        return ""
    text = f"Price ({country}): {formatted}"
    discount = row.select_one(".tab_item_purchase .discount_pct")
    if discount and (percentage := discount.get_text(strip=True)):
        text += f" ({percentage})"
    return text

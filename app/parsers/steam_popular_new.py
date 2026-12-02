import json
import re
from datetime import UTC, datetime, timedelta
from typing import override
from urllib.parse import parse_qs, urlsplit

from bs4 import BeautifulSoup, Tag
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.remote.webdriver import WebDriver
from selenium.webdriver.support.ui import WebDriverWait

from app.extensions.parsers.exceptions import FeedUnavailable
from app.extensions.parsers.hash import ItemLinkHashExtension
from app.extensions.parsers.selenium import SeleniumParserExtension
from app.serializers.feed import Item
from app.utils.datetime import parse_datetime
from app.utils.html import require_tag, required_attr, required_text

_STORE_HOST = "store.steampowered.com"
_STORE = f"https://{_STORE_HOST}"
_MONTH = "Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec"
_RELEASE_DATE = re.compile(
    rf"(?:(?:{_MONTH}) [0-9]{{1,2}}|[0-9]{{1,2}} (?:{_MONTH})), [0-9]{{4}}"
)
_ITEM_KEY = re.compile(r"(App|Sub|Bundle)_([1-9][0-9]*)")
_TAB = "tab_newreleases_content_trigger"
_TAB_LIST = f'#tab_newreleases_content > .tab_content_items[aria-labelledby="{_TAB}"]'


class SteamPopularNewFeed(ItemLinkHashExtension, SeleniumParserExtension):
    success_result_delay = timedelta(hours=1)
    _page_load_timeout_seconds = 20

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
            html = await self._fetch_html(f"{_STORE}/?l=english&cc={country}#{_TAB}")
        except TimeoutException as exc:
            raise FeedUnavailable(self.feed.url, "steam_tab_not_ready") from exc

        soup = BeautifulSoup(html, "lxml", from_encoding="utf-8")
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

        tab = require_tag(soup.select_one(_TAB_LIST), "Steam Popular New Releases list")
        if tab.find(
            string=lambda value: bool(value and value.strip()), recursive=False
        ):
            raise ValueError("Unexpected text in Steam Popular New Releases list")

        observed_at = datetime.now(UTC)
        items: dict[str, Item] = {}
        for row in tab.find_all(recursive=False):
            if (
                not isinstance(row, Tag)
                or row.name != "a"
                or "tab_row_item" not in row.get_attribute_list("class")
            ):
                raise ValueError("Unexpected row in Steam Popular New Releases list")
            item = _parse_row(row, country, observed_at)
            items.setdefault(item.link, item)
        return list(items.values())

    @override
    def make_actions(self, driver: WebDriver) -> None:
        status = driver.execute_script(
            "return performance.getEntriesByType('navigation')[0]?.responseStatus;"
        )
        if status != 200:
            raise FeedUnavailable(self.feed.url, f"steam_http_{status}")

        WebDriverWait(driver, 10).until(
            lambda browser: browser.execute_script(
                """
                const trigger = document.getElementById(arguments[0]);
                const list = document.querySelector(arguments[1]);
                return Boolean(Array.isArray(window.GHomepage?.oDisplayLists?.popular_new)
                    && trigger?.getAttribute('aria-selected') === 'true'
                    && list?.getClientRects().length);
                """,
                _TAB,
                _TAB_LIST,
            )
        )
        # Steam sends more rows than it displays. Keep the rendered rows only.
        driver.execute_script(
            """
            const list = document.querySelector(arguments[0]);
            for (const row of list.querySelectorAll(':scope > a.tab_row_item')) {
                if (!row.getClientRects().length || getComputedStyle(row).visibility === 'hidden') {
                    row.remove();
                }
            }
            """,
            _TAB_LIST,
        )


def _parse_row(row: Tag, country: str, observed_at: datetime) -> Item:
    key = _ITEM_KEY.fullmatch(required_attr(row, "data-ds-itemkey", "Steam item key"))
    if key is None:
        raise ValueError("Invalid Steam item key")
    kind, item_id = key.groups()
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

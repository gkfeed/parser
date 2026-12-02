import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from urllib.parse import urlsplit

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.core.parsers import create_parser
from app.extensions.parsers.exceptions import FeedUnavailable
from app.extensions.parsers.hash import ItemsHashExtension
from app.serializers.feed import Feed
from app.services.selenium import SeleniumGetHtmlArgs, SeleniumService

pytestmark = pytest.mark.integration

STORE = "https://store.steampowered.com"


def store_page(rows: str, *, country: str = "DE") -> str:
    return f"""
        <!doctype html>
        <script>
            window.addEventListener('load', () => {{
                document.querySelectorAll('.reserve').forEach(row => row.style.display = 'none');
                window.GHomepage = {{oDisplayLists: {{popular_new: []}}}};
            }});
        </script>
        <div id="application_config" data-config='{{"COUNTRY":"{country}","LANGUAGE":"english"}}'></div>
        <a id="tab_newreleases_content_trigger" aria-selected="true">Popular New Releases</a>
        <div id="tab_newreleases_content">
            <div class="tab_content_items" aria-labelledby="tab_newreleases_content_trigger" role="list">
                {rows}
            </div>
        </div>
        <div id="tab_topsellers_content">
            <div class="tab_content_items">{store_row("app/789", "Top Seller")}</div>
        </div>
    """


def store_row(
    path: str,
    title: str,
    *,
    date: str = "",
    price: str = "",
    discount: str = "",
    extra_class: str = "",
) -> str:
    kind, item_id, *_ = path.split("/")
    return f"""
        <a href="{STORE}/{path}/?snr=1" class="tab_row_item {extra_class}"
            data-ds-itemkey="{kind.title()}_{item_id}">
            <div class="tab_item_title">{title}</div>
            <div class="tab_item_release_date">{date}</div>
            <div class="tab_item_purchase">
                <div class="discount_pct">{discount}</div>
                <div class="discount_final_price">{price}</div>
            </div>
        </a>
    """


@pytest.fixture
async def storefront(monkeypatch):
    body = ""
    status = 200

    def respond(new_body: str, new_status: int = 200) -> None:
        nonlocal body, status
        body, status = new_body, new_status

    async def handle(request):
        assert request.query == {"l": "english", "cc": "DE"}
        return web.Response(text=body, status=status, content_type="text/html")

    app = web.Application()
    app.router.add_get("/", handle)
    async with TestServer(app) as server:
        original_request = SeleniumService.get_html

        async def route_request(args: SeleniumGetHtmlArgs) -> str:
            url = urlsplit(args.url)
            assert url.hostname == "store.steampowered.com"
            local = replace(
                args, url=str(server.make_url(f"/?{url.query}#{url.fragment}"))
            )
            return await asyncio.to_thread(lambda: asyncio.run(original_request(local)))

        monkeypatch.setattr(SeleniumService, "get_html", route_request)
        yield respond


async def test_steam_saves_a_product_once_per_feed(
    storefront, feed_repository, items_repository
):
    feed = await feed_repository.create(
        Feed(id=0, type="steam:popular-new", title="Steam", url=f"{STORE}/?cc=de")
    )
    parser = create_parser(feed)
    assert isinstance(parser, ItemsHashExtension)

    async def poll():
        items = await parser.apply_hashes(await parser.items)
        return await items_repository.add_items_to_feed(feed, items)

    dlc = store_row(
        "app/123/Add_On",
        "Add &amp; On",
        date="Released: 2 Dec, 2026",
        price="17,99€",
        discount="-10%",
    )
    bundle = store_row(
        "bundle/123/Edition", "Edition", date="Coming Soon", price="Free"
    )
    reserve = store_row("app/456", "Hidden reserve item", extra_class="reserve")
    storefront(store_page(dlc + bundle + dlc + reserve))
    before_poll = datetime.now(UTC)
    dlc_item, bundle_item = await poll()
    assert dlc_item.title == "Add & On"
    assert dlc_item.link == f"{STORE}/app/123/"
    assert dlc_item.date == datetime(2026, 12, 2, tzinfo=UTC)
    assert "17,99€" in dlc_item.text and "-10%" in dlc_item.text
    assert bundle_item.link == f"{STORE}/bundle/123/"
    assert before_poll <= bundle_item.date <= datetime.now(UTC)
    assert "Free" in bundle_item.text

    changed = store_row(
        "app/123/Renamed", "Add-On", date="Released: Dec 2, 2026", price="19,99€"
    )
    storefront(store_page(bundle + changed))
    assert await poll() == []
    storefront(store_page(""))
    assert await poll() == []
    storefront(store_page(changed))
    assert await poll() == []
    assert {item.link: item.text for item in await items_repository.get_all(feed)} == {
        dlc_item.link: dlc_item.text,
        bundle_item.link: bundle_item.text,
    }


async def test_steam_distinguishes_empty_results_from_source_failures(storefront):
    feed = Feed(id=1, type="steam:popular-new", title="Steam", url=f"{STORE}/?cc=DE")
    parser = create_parser(feed)
    storefront(store_page(""))
    assert await parser.items == []

    storefront("Service unavailable", 503)
    with pytest.raises(FeedUnavailable):
        await parser.items

    storefront("<html>Steam maintenance</html>")
    with pytest.raises(FeedUnavailable):
        await parser.items

    storefront(store_page(store_row("app/123", "")))
    with pytest.raises(ValueError):
        await parser.items

    storefront(store_page("", country="US"))
    with pytest.raises(FeedUnavailable):
        await parser.items

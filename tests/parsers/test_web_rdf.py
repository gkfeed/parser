import pytest

from app.parsers.web import WebFeed

from . import fetch_items  # noqa: F401

RDF_FEED_DATA = {
    "type": "web",
    "parser": WebFeed,
    "url": "https://www.ccc.de/de/rss/updates.rdf",
}


@pytest.mark.parametrize("fetch_items", [RDF_FEED_DATA], indirect=True)
async def test_rss_1_feed(fetch_items):  # noqa: F811
    assert fetch_items
    for item in fetch_items:
        assert item.title
        assert item.text
        assert item.link.startswith("https://www.ccc.de/")
    # Each item has its own dc:date rather than a shared fallback.
    assert len({item.date for item in fetch_items}) > 1

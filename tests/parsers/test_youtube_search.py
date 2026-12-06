import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import pytest

from app.parsers.youtube import YoutubeFeed

from . import fetch_items  # noqa


def _feed(query: str) -> dict:
    params = urlencode({"search_query": query})
    return {
        "type": "yt",
        "parser": YoutubeFeed,
        "url": f"https://www.youtube.com/results?{params}",
    }


@pytest.mark.parametrize("fetch_items", [_feed("Factorio")], indirect=True)
async def test_youtube_search_results(fetch_items):  # noqa: F811
    assert len({item.title for item in fetch_items}) > 1
    now = datetime.now(UTC)
    for item in fetch_items:
        assert item.text
        assert item.title.startswith("YT: ")
        assert now - timedelta(days=3, minutes=5) <= item.date <= now
        assert re.fullmatch(r"https://www\.youtube\.com/watch\?v=[\w-]{11}", item.link)


@pytest.mark.parametrize("fetch_items", [_feed("qzxv910y117zzzz")], indirect=True)
async def test_youtube_search_can_be_empty(fetch_items):  # noqa: F811
    assert fetch_items == []

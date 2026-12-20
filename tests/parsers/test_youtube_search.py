import re
from datetime import UTC, datetime, timedelta

import pytest

from app.parsers.youtube import YoutubeFeed

from . import fetch_items  # noqa


@pytest.mark.parametrize(
    "fetch_items",
    [
        {
            "type": "yt",
            "parser": YoutubeFeed,
            "url": "https://www.youtube.com/results?search_query=Factorio",
        }
    ],
    indirect=True,
)
async def test_youtube_search_results(fetch_items):  # noqa: F811
    assert len({item.title for item in fetch_items}) > 1
    now = datetime.now(UTC)
    for item in fetch_items:
        assert item.text
        assert item.title.startswith("YT: ")
        assert now - timedelta(days=3, minutes=5) <= item.date <= now
        assert re.fullmatch(r"https://www\.youtube\.com/watch\?v=[\w-]{11}", item.link)

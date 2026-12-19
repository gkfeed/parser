from datetime import UTC

import pytest

from app.parsers.github import GithubFeed

from . import fetch_items  # noqa

GITHUB_FEED_DATA = {
    "type": "github",
    "parser": GithubFeed,
    "url": "https://github.com/yt-dlp/yt-dlp",
}


@pytest.mark.parametrize("fetch_items", [GITHUB_FEED_DATA], indirect=True)
async def test_github_feed(fetch_items):  # noqa: F811
    assert fetch_items
    assert any(item.text.strip() for item in fetch_items)
    for item in fetch_items:
        assert item.link.startswith(f"{GITHUB_FEED_DATA['url']}/releases/tag/")
        version = item.link.rsplit("/", 1)[-1]
        assert version and version in item.title
        assert item.date.tzinfo == UTC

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
    assert len(fetch_items) != 0

import pytest

from app.parsers.github import GithubFeed

from . import fetch_items  # noqa

GITHUB_FEED_DATA = [
    {"type": "github", "parser": GithubFeed, "url": url}
    for url in (
        "https://github.com/yt-dlp/yt-dlp",
        "https://github.com/astral-sh/uv/",
    )
]


@pytest.mark.parametrize("fetch_items", GITHUB_FEED_DATA, indirect=True)
async def test_github_feed(fetch_items):  # noqa: F811
    assert fetch_items
    assert any(item.text.strip() for item in fetch_items)
    for item in fetch_items:
        assert item.title
        assert item.guid
        assert item.link.startswith("https://github.com/")
        assert "/releases/tag/" in item.link
        assert item.date.tzinfo is not None

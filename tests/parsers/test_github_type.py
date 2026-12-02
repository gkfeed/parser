import pytest

from app.configs.workers import light_parsers
from app.core.parser_id import ParserId
from app.core.parsers import FeedParsingContext
from app.parsers import PARSERS
from app.serializers.feed import Feed

pytestmark = pytest.mark.integration


async def test_github_repository_feed_is_registered_and_fetches_releases():
    feed = Feed(
        id=1,
        title="yt-dlp releases",
        type="github",
        url="https://github.com/yt-dlp/yt-dlp/",
    )
    assert ParserId.GITHUB in light_parsers
    context = FeedParsingContext()
    context.register_parser(ParserId.GITHUB, PARSERS[ParserId.GITHUB])
    items = await context.execute_parser(feed, {})
    assert items
    assert all(item.guid and item.date and item.title for item in items)
    assert all(
        item.link.startswith("https://github.com/yt-dlp/yt-dlp/releases/tag/")
        for item in items
    )
    assert any(item.text for item in items)


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/owner/repository",
        "https://github.com/owner",
        "https://github.com/owner/repository/issues",
    ],
)
async def test_github_feed_rejects_non_repository_urls(url):
    feed = Feed(id=1, title="Invalid", type="github", url=url)
    parser = PARSERS[ParserId.GITHUB](feed, {})
    with pytest.raises(ValueError):
        await parser.items

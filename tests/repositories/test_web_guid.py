import pytest

from app.parsers.web import WebFeed
from app.services.rss import RSSParser


@pytest.mark.parametrize("guid", [" ", "\n  "])
async def test_whitespace_guid_behaves_like_missing_guid(
    create_feed, items_repository, guid
):
    feed = await create_feed()
    parser = WebFeed(feed)
    posts = "".join(
        f"<item><title>Post {i}</title><link>https://example.org/{i}</link>"
        f"<pubDate>Thu, 22 Oct 2026 08:00:00 GMT</pubDate><guid>{guid}</guid></item>"
        for i in (1, 2)
    )
    rss = f"<rss version='2.0'><channel>{posts}</channel></rss>"

    async def ingest(xml):
        items = RSSParser.items_from_feed(RSSParser.parse_bytes(xml.encode()))
        return await items_repository.add_items_to_feed(
            feed, await parser.apply_hashes(items)
        )

    await ingest(rss)
    saved = await items_repository.get_all(feed)
    assert {item.title for item in saved} == {"Post 1", "Post 2"}
    assert await ingest(rss.replace(f"<guid>{guid}</guid>", "")) == []

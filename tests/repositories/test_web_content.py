from app.parsers.web import WebFeed
from app.services.rss import RSSParser


async def test_blank_description_preserves_distinct_posts(
    create_feed, items_repository
):
    feed = await create_feed()
    posts = "".join(
        f"<item><title>News</title><link>https://example.org/{i}</link>"
        "<pubDate>Thu, 22 Oct 2026 08:00:00 GMT</pubDate>"
        "<description> \n </description>"
        f"<content:encoded> Article {i} </content:encoded></item>"
        for i in (1, 2)
    )
    rss = (
        '<rss version="2.0" xmlns:content="http://purl.org/rss/1.0/modules/content/">'
        f"<channel>{posts}</channel></rss>"
    )
    items = RSSParser.items_from_feed(RSSParser.parse_bytes(rss.encode()))
    await items_repository.add_items_to_feed(
        feed, await WebFeed(feed).apply_hashes(items)
    )

    saved = await items_repository.get_all(feed)
    assert {item.text for item in saved} == {" Article 1 ", " Article 2 "}

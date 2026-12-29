from datetime import UTC, datetime

import pytest

from app.services.rss import RSSParser


@pytest.mark.parametrize(
    ("zone", "utc_hour"),
    [
        ("PST", 18),
        ("PDT", 17),
        ("MST", 17),
        ("MDT", 16),
        ("CST", 16),
        ("CDT", 15),
        ("EST", 15),
        ("EDT", 14),
        ("GMT", 10),
        ("UT", 10),
        ("-0800", 18),
        ("+0300 (PST)", 7),
        ("", 10),
    ],
)
def test_rss_publication_instant(zone: str, utc_hour: int) -> None:
    xml = (
        "<rss version='2.0'><channel><item><title>Post</title>"
        "<link>https://example.com/post</link>"
        f"<pubDate>Mon, 28 Dec 2026 10:00:00 {zone}</pubDate>"
        "</item></channel></rss>"
    )
    (item,) = RSSParser.items_from_feed(RSSParser.parse_bytes(xml.encode()))

    assert item.date == datetime(2026, 12, 28, utc_hour, tzinfo=UTC)

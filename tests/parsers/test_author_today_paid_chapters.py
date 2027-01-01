from datetime import UTC, datetime, timedelta

import pytest

from app.parsers.author_today import AuthorTodayFeed
from app.serializers.feed import Feed, Item

BOOK_URL = "https://author.today/work/706090"

PUBLISH_TIME = (
    '<span class="chapter-publish-time"><span class="hint-top-right" '
    'data-format="calendar-xs" data-hint="Время публикации: " '
    'data-time="{}"></span></span>'
)
LOCK = (
    '<span class="text-muted hint-top text-sm ml-sm" data-hint="Платный доступ">'
    '<i class="icon-lock"></i></span>'
)
FREE_TIME = PUBLISH_TIME.format("2026-12-21T21:01:19.9670000Z")
PAID_TIME = PUBLISH_TIME.format("2026-12-31T21:00:16.1700000Z")

FREE_CHAPTER = (
    '<li> <a href="/reader/706090/6860735" rel="nofollow">Глава 1</a> '
    f"{FREE_TIME} </li>"
)
PAID_CHAPTER = f"<li> <span>Глава 12</span> {LOCK} {PAID_TIME} </li>"

FREE_ITEM = {
    "title": "Глава 1",
    "text": "Глава 1",
    "date": datetime(2026, 12, 21, 21, 1, 19, 967000, tzinfo=UTC),
    "link": "https://author.today/reader/706090/6860735",
}
PAID_ITEM = {
    "title": "Глава 12",
    "text": "Глава 12",
    "date": datetime(2026, 12, 31, 21, 0, 16, 170000, tzinfo=UTC),
    "link": BOOK_URL,
}


async def _read_book(*chapters: str) -> list[Item]:
    parser = AuthorTodayFeed(
        Feed(id=1, title="Book", url=BOOK_URL, type="author.today")
    )
    html = (
        '<div id="tab-chapters"><ul class="table-of-content">'
        f"{''.join(chapters)}</ul></div>"
    )
    parser.cache.set_with_expiry(BOOK_URL, html.encode(), timedelta(minutes=5))
    return await parser.items


@pytest.mark.parametrize(
    ("chapters", "expected"),
    [
        ((FREE_CHAPTER, PAID_CHAPTER), [FREE_ITEM, PAID_ITEM]),
        ((FREE_CHAPTER,), [FREE_ITEM]),
    ],
    ids=["free_and_paid", "all_free"],
)
async def test_book_chapters_are_delivered(chapters, expected):
    items = await _read_book(*chapters)

    assert [item.model_dump(include=set(FREE_ITEM)) for item in items] == expected


@pytest.mark.parametrize(
    "chapter",
    [
        f"<li> <span>Глава 12</span> {PAID_TIME} </li>",
        f"<li> <span></span> {LOCK} {PAID_TIME} </li>",
        f"<li> {LOCK} {PAID_TIME} </li>",
    ],
    ids=["no_link_and_no_lock", "paid_empty_title", "paid_missing_title"],
)
async def test_malformed_chapter_fails_the_feed(chapter):
    with pytest.raises(ValueError, match=r"Author\.Today chapter"):
        await _read_book(FREE_CHAPTER, chapter)

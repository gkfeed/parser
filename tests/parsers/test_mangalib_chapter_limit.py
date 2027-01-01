import json
from datetime import timedelta

import pytest

from app.parsers.mangalib import MangaLibFeed
from app.serializers.feed import Feed

SLUG = "29916--ag-yeog-uiending-eunjug-eumppun"
API_URL = f"https://api.cdnlibs.org/api/manga/{SLUG}/chapters"


@pytest.mark.parametrize(
    ("chapter_count", "oldest_delivered"),
    [(27, 1), (40, 11)],
    ids=["batch_of_27", "capped_at_30"],
)
async def test_batch_upload_is_delivered_newest_first(chapter_count, oldest_delivered):
    parser = MangaLibFeed(
        Feed(
            id=1,
            title="Manga",
            url=f"https://mangalib.org/ru/manga/{SLUG}",
            type="mangalib",
        )
    )
    chapters = [
        {
            "volume": "1",
            "number": str(number),
            "name": None,
            "branches": [{"created_at": "2026-12-31T12:00:00.000000Z"}],
        }
        for number in range(1, chapter_count + 1)
    ]
    response = json.dumps({"data": chapters}).encode()
    parser.cache.set_with_expiry(API_URL, response, timedelta(minutes=5))

    items = await parser.items

    assert [item.title for item in items] == [
        f"Том 1, Глава {number}"
        for number in range(chapter_count, oldest_delivered - 1, -1)
    ]

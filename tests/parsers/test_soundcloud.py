import pytest

from app.parsers.soundcloud import SoundCloudFeed

from . import fetch_items  # noqa: F401

SOUNDCLOUD_FEED_DATA = {
    "type": "soundcloud",
    "parser": SoundCloudFeed,
    "url": "https://soundcloud.com/odesza",
}


@pytest.mark.parametrize("fetch_items", [SOUNDCLOUD_FEED_DATA], indirect=True)
async def test_soundcloud_feed(fetch_items):  # noqa: F811
    assert fetch_items
    for item in fetch_items:
        assert item.link.startswith("https://soundcloud.com/odesza/")

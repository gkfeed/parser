from urllib.parse import urlsplit

import pytest

from app.parsers.soundcloud import SoundCloudFeed

from . import fetch_items  # noqa

SOUNDCLOUD_FEED_DATA = [
    {"type": "soundcloud", "parser": SoundCloudFeed, "url": url}
    for url in (
        "https://soundcloud.com/odesza",
        "https://soundcloud.com/odesza/tracks",
    )
]


@pytest.mark.parametrize(
    "fetch_items", SOUNDCLOUD_FEED_DATA, ids=["profile", "tracks"], indirect=True
)
async def test_soundcloud_feed(fetch_items):  # noqa: F811
    assert fetch_items
    for item in fetch_items:
        link = urlsplit(item.link)
        assert (link.scheme, link.netloc) == ("https", "soundcloud.com")
        assert link.path.startswith("/odesza/")
        track_slug = link.path.removeprefix("/odesza/")
        assert track_slug and track_slug != "tracks" and "/" not in track_slug

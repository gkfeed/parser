import pytest

from app.parsers.dzen import DzenFeed

from . import fetch_items  # noqa: F401


@pytest.mark.parametrize(
    "fetch_items",
    [
        {"type": "dzen", "parser": DzenFeed, "url": url}
        for url in (
            "https://dzen.ru/jony_me",
            "https://dzen.ru/tatyanareva",
            "https://dzen.ru/id/606fd806cc13cb3c58c05cf5",
        )
    ],
    indirect=True,
)
async def test_dzen_channel_videos(fetch_items):  # noqa: F811
    assert fetch_items
    assert fetch_items == sorted(
        fetch_items, key=lambda item: (item.date, item.link), reverse=True
    )
    for item in fetch_items:
        assert item.text
        assert item.date.tzinfo is not None
        assert item.link.startswith(
            ("https://dzen.ru/video/watch/", "https://dzen.ru/shorts/")
        )


@pytest.mark.integration
async def test_empty_and_unknown_channels():
    from app.extensions.parsers.exceptions import FeedUnavailable
    from app.serializers.feed import Feed

    def channel(url):
        return DzenFeed(Feed(id=1, title="Дзен", type="dzen", url=url), {})

    assert await channel("https://dzen.ru/kinopoisk").items == []
    with pytest.raises(FeedUnavailable):
        await channel("https://dzen.ru/this-channel-does-not-exist-xxzz123987").items


@pytest.mark.integration
async def test_channel_url_variants_share_item_identity():
    from app.serializers.feed import Feed

    urls = (
        "https://dzen.ru/jony_me",
        "https://zen.yandex.ru/id/62821ad11b28a94248399434?from=channel",
    )
    results = []
    for url in urls:
        parser = DzenFeed(Feed(id=1, title="Дзен", type="dzen", url=url), {})
        results.append(await parser.apply_hashes(await parser.items))
    assert {item.hash for item in results[0]} == {item.hash for item in results[1]}

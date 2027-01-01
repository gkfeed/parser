import re
from datetime import UTC, datetime
from typing import Any, ClassVar, Self

import pytest

from app.parsers.youtube import YoutubeFeed
from app.serializers.feed import Feed, Item

PLAYLIST_URL = "https://www.youtube.com/playlist?list=PLtest"
CHANNEL_URL = "https://www.youtube.com/@test/videos"


def _date(year: int, month: int = 1, day: int = 1) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)


def _video(name: str, published: datetime, **listed: Any) -> dict[str, Any]:
    """A YouTube video; ``listed`` overrides how the playlist page shows it."""
    return {"id": name, "published": published, "listed": listed}


class FakeYoutube:
    """Answers like yt-dlp: flat lists have coarse dates, videos have exact ones."""

    videos: ClassVar[list[dict[str, Any]]] = []
    video_requests: ClassVar[int] = 0

    def __init__(self, options: dict[str, Any]) -> None:
        self.options = options

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *args: object) -> None:
        pass

    def extract_info(self, url: str, *, download: bool) -> dict[str, Any] | None:
        if url not in (PLAYLIST_URL, CHANNEL_URL):
            video_id = re.split(r"[/=]", url)[-1]
            return self._full(
                next(video for video in self.videos if video["id"] == video_id)
            )
        last = int(self.options["playlist_items"].removeprefix("1-"))
        extract = self._flat if self.options["extract_flat"] else self._full
        return {
            "channel": "Test channel",
            "entries": [extract(video) for video in self.videos[:last]],
        }

    def _flat(self, video: dict[str, Any]) -> dict[str, Any]:
        coarse = video["published"].replace(month=1, day=1)
        return {
            "id": video["id"],
            "title": video["id"],
            "url": f"https://www.youtube.com/watch?v={video['id']}",
            "timestamp": coarse.timestamp(),
            **video["listed"],
        }

    def _full(self, video: dict[str, Any]) -> dict[str, Any] | None:
        type(self).video_requests += 1
        if video.get("lookup") == "fails":
            self.options["logger"].error(f"[youtube] {video['id']}: Video unavailable")
            return None
        return {
            "id": video["id"],
            "title": video["id"],
            "webpage_url": f"https://www.youtube.com/watch?v={video['id']}",
            "timestamp": None
            if video.get("lookup") == "has no date"
            else video["published"].timestamp(),
        }


@pytest.fixture(autouse=True)
def fake_youtube(monkeypatch) -> type[FakeYoutube]:
    monkeypatch.setattr("app.workers.youtube.yt_dlp.YoutubeDL", FakeYoutube)
    monkeypatch.setattr(FakeYoutube, "video_requests", 0)
    return FakeYoutube


async def _parse(videos: list[dict[str, Any]], url: str = PLAYLIST_URL) -> list[Item]:
    FakeYoutube.videos = videos
    return await YoutubeFeed(Feed(id=1, title="YouTube", type="yt", url=url)).items


def _old_videos(count: int) -> list[dict[str, Any]]:
    return [_video(f"old{n}", _date(2000 + n, 6, 15)) for n in range(count)]


@pytest.mark.parametrize("position", [0, 6, 12], ids=["start", "middle", "end"])
async def test_newest_video_is_returned_from_any_position(position: int) -> None:
    videos = _old_videos(12)
    videos.insert(position, _video("new", _date(2026, 12, 18)))

    items = await _parse(videos)

    assert {item.text for item in items} == {"new", "old11", "old10", "old9", "old8"}
    newest = next(item for item in items if item.text == "new")
    assert newest.date == _date(2026, 12, 18)
    assert newest.title == "YT: Test channel"
    assert newest.link == "https://www.youtube.com/watch?v=new"


@pytest.mark.parametrize("newest_first", [True, False])
async def test_tied_coarse_dates_keep_the_real_newest(
    newest_first: bool, fake_youtube: type[FakeYoutube]
) -> None:
    same_year = [_video(f"day{day}", _date(2026, 3, day)) for day in range(1, 29)]
    if newest_first:
        same_year.reverse()

    items = await _parse(_old_videos(6) + same_year)

    assert {item.text for item in items} == {f"day{day}" for day in range(24, 29)}
    assert {item.date for item in items} == {_date(2026, 3, d) for d in range(24, 29)}
    assert fake_youtube.video_requests <= 20


async def test_newest_inside_an_unordered_tie_is_returned() -> None:
    newer = [_video(f"newer{day}", _date(2026, 3, day)) for day in range(1, 5)]
    days = [3, 5, 2, 28, 1, 4, 6]
    tied = [_video(f"tied{day}", _date(2025, 3, day)) for day in days]

    items = await _parse([*_old_videos(6), *newer, *tied])

    assert {item.text for item in items} == {
        "newer1",
        "newer2",
        "newer3",
        "newer4",
        "tied28",
    }


async def test_resolved_dates_are_not_requested_again(
    fake_youtube: type[FakeYoutube],
) -> None:
    videos = _old_videos(12)
    first = await _parse(videos)
    requests = fake_youtube.video_requests

    second = await _parse(videos)

    assert second == first
    assert fake_youtube.video_requests == requests


@pytest.mark.parametrize(
    "listed",
    [
        {"title": "[Private video]", "timestamp": None},
        {"title": "[Deleted video]", "timestamp": None},
        {"live_status": "is_upcoming", "timestamp": None},
    ],
    ids=["private", "deleted", "upcoming"],
)
async def test_unavailable_entry_does_not_hide_the_newest(
    listed: dict[str, Any],
) -> None:
    unavailable = _video("unavailable", _date(2026, 12, 20), **listed)
    newest = _video("new", _date(2026, 12, 18))

    items = await _parse([*_old_videos(12), newest, unavailable])

    assert {item.text for item in items} == {"new", "old11", "old10", "old9", "old8"}


async def test_short_without_listed_date_keeps_its_watch_link() -> None:
    short = _video(
        "short",
        _date(2026, 12, 18),
        url="https://www.youtube.com/shorts/short",
        timestamp=None,
    )

    items = await _parse([*_old_videos(12), short])

    newest = next(item for item in items if item.text == "short")
    assert newest.date == _date(2026, 12, 18)
    assert newest.link == "https://www.youtube.com/watch?v=short"


@pytest.mark.parametrize("lookup", ["fails", "has no date"])
@pytest.mark.parametrize("path", ["watch?v=", "shorts/"])
async def test_failed_lookup_uses_listed_date_until_a_retry_succeeds(
    lookup: str, path: str
) -> None:
    new = _video("new", _date(2026, 12, 18), url=f"https://www.youtube.com/{path}new")
    videos = [*_old_videos(12), new]

    first = await _parse([*videos[:-1], {**new, "lookup": lookup}])
    second = await _parse(videos)

    texts = {"new", "old11", "old10", "old9", "old8"}
    assert {item.text for item in first} == texts
    assert {item.text for item in second} == texts
    approximate = next(item for item in first if item.text == "new")
    exact = next(item for item in second if item.text == "new")
    assert approximate.date == _date(2026)
    assert exact.date == _date(2026, 12, 18)
    assert approximate.link == exact.link == "https://www.youtube.com/watch?v=new"


@pytest.mark.parametrize("lookup", ["fails", "has no date"])
async def test_failed_lookup_without_listed_date_is_skipped(lookup: str) -> None:
    short = _video("short", _date(2026, 12, 18), timestamp=None)

    items = await _parse([*_old_videos(12), {**short, "lookup": lookup}])

    assert {item.text for item in items} == {"old11", "old10", "old9", "old8", "old7"}


async def test_failure_in_the_first_videos_fails_the_feed() -> None:
    first, *rest = _old_videos(12)

    with pytest.raises(ValueError, match="Video unavailable"):
        await _parse([{**first, "lookup": "fails"}, *rest])


async def test_playlist_shorter_than_limit_is_returned_whole() -> None:
    items = await _parse(_old_videos(3))

    assert [item.text for item in items] == ["old0", "old1", "old2"]


async def test_channel_keeps_its_own_order(fake_youtube: type[FakeYoutube]) -> None:
    items = await _parse(_old_videos(12), CHANNEL_URL)

    assert [item.text for item in items] == ["old0", "old1", "old2", "old3", "old4"]
    assert fake_youtube.video_requests == 0

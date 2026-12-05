import asyncio
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any, ClassVar
from urllib.parse import parse_qs, urlencode, urlsplit

import structlog
from yt_dlp.extractor.youtube import YoutubeSearchURLIE as UpstreamYoutubeSearchURLIE
from yt_dlp.utils import ExtractorError

from app.serializers.feed import Item
from app.services.http import HttpService
from app.services.ytdlp import BaseExtractionMode, YtdlpInfoExtractor

logger = structlog.get_logger(__name__)
_SEARCH_URL = "https://www.youtube.com/results"
_WATCH_URL = "https://www.youtube.com/watch"
_VIDEO_ID = re.compile(r"[A-Za-z0-9_-]{11}")
_PLAYER_RESPONSE = re.compile(rb"<script[^>]*>\s*var ytInitialPlayerResponse\s*=\s*")
_LOOKBACK = timedelta(days=3)
_MAX_RESULTS = 60
_MAX_PAGES = 8


def is_youtube_search_url(url: str) -> bool:
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    return (
        parts.scheme in {"http", "https"}
        and parts.netloc.lower() in {"youtube.com", "www.youtube.com", "m.youtube.com"}
        and parts.path.rstrip("/") == "/results"
    )


class YoutubeSearchURLIE(UpstreamYoutubeSearchURLIE):
    """Keep yt-dlp's extractor key and require a recognizable search response."""

    _pages = 0

    def _extract_response(self, *args, **kwargs):
        self._pages += 1
        if self._pages > _MAX_PAGES:
            raise ExtractorError("YouTube search exceeded its page limit")
        # A top-level "contents" key alone can also describe an unexpected page.
        kwargs["check_get_keys"] = (
            (
                "contents",
                "twoColumnSearchResultsRenderer",
                "primaryContents",
                "sectionListRenderer",
                "contents",
            ),
            (
                "onResponseReceivedCommands",
                0,
                "appendContinuationItemsAction",
                "continuationItems",
            ),
        )
        return super()._extract_response(*args, **kwargs)


class _SearchMode(BaseExtractionMode):
    extractor_class = YoutubeSearchURLIE
    opts: ClassVar[dict[str, Any]] = {
        **BaseExtractionMode.opts,
        "socket_timeout": 15,
        "extractor_retries": 1,
        "ignoreerrors": False,
        "extractor_args": {"youtube": {"raise_incomplete_data": ["true"]}},
    }


async def search_videos(url: str, started_at: datetime) -> list[Item]:
    queries = parse_qs(urlsplit(url).query, keep_blank_values=True).get(
        "search_query", []
    )
    if len(queries) != 1 or not (query := queries[0].strip()):
        raise ValueError("YouTube search URL needs one non-empty search_query")

    window_start = started_at - _LOOKBACK
    # YouTube's query filter takes a calendar date. Apply the exact window below.
    after = window_start.date() - timedelta(days=1)
    params = urlencode({"search_query": f"{query} after:{after}"})
    result = await YtdlpInfoExtractor.get_info(
        f"{_SEARCH_URL}?{params}", _SearchMode(), max_videos=_MAX_RESULTS + 1
    )
    entries = result.get("entries")
    if not isinstance(entries, list):
        raise TypeError("YouTube search returned no entries list")
    if len(entries) > _MAX_RESULTS:
        logger.warning("youtube_search_result_limit_reached", limit=_MAX_RESULTS)

    video_ids = _search_video_ids(entries[:_MAX_RESULTS])
    videos = []
    limit = asyncio.Semaphore(5)
    async with asyncio.timeout(90), asyncio.TaskGroup() as group:
        tasks = [
            group.create_task(_get_video(video_id, limit)) for video_id in video_ids
        ]
    for task in tasks:
        item = task.result()
        if item is not None and window_start <= item.date <= started_at:
            videos.append(item)
    return sorted(videos, key=lambda item: (item.date, item.link))


def _search_video_ids(entries: list) -> list[str]:
    video_ids: dict[str, None] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise TypeError("YouTube search returned a malformed entry")
        if entry.get("ie_key") != "Youtube":
            continue
        if entry.get("live_status") in {"is_live", "is_upcoming"}:
            continue
        video_id = entry.get("id")
        if not isinstance(video_id, str) or not _VIDEO_ID.fullmatch(video_id):
            raise ValueError("YouTube search returned an invalid video ID")
        video_ids[video_id] = None
    return list(video_ids)


async def _get_video(video_id: str, limit: asyncio.Semaphore) -> Item | None:
    link = f"{_WATCH_URL}?v={video_id}"
    async with limit:
        page = await HttpService.get_response(link + "&hl=en", max_bytes=8 * 1024**2)
    if page.status != 200:
        raise ValueError(
            f"YouTube watch request for {video_id} returned HTTP {page.status}"
        )

    match = _PLAYER_RESPONSE.search(page.content)
    if match is None:
        raise ValueError(f"YouTube watch page for {video_id} has no player response")
    end = page.content.index(b"</script>", match.end())
    player, _ = json.JSONDecoder().raw_decode(page.content[match.end() : end].decode())
    status = player["playabilityStatus"]
    if status["status"] == "ERROR" and status.get("reason") in {
        "This video is unavailable",
        "This video is private",
    }:
        return None
    if status["status"] != "OK":
        raise ValueError(
            f"YouTube watch page for {video_id} returned {status['status']}"
        )

    details = player["videoDetails"]
    if details["videoId"] != video_id:
        raise ValueError(
            f"YouTube watch page returned a different video for {video_id}"
        )
    metadata = player["microformat"]["playerMicroformatRenderer"]
    unlisted = metadata["isUnlisted"]
    if not isinstance(unlisted, bool):
        raise TypeError(f"YouTube video {video_id} has invalid visibility")
    if unlisted or details.get("isLive"):
        return None
    date = datetime.fromisoformat(metadata["publishDate"])
    title = details["title"].strip()
    author = details["author"].strip()
    if not title or not author or date.tzinfo is None:
        raise ValueError(f"YouTube video {video_id} has incomplete metadata")
    return Item(title="YT: " + author, text=title, date=date.astimezone(UTC), link=link)

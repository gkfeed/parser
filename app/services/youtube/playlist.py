from datetime import timedelta
from typing import Any, ClassVar

import structlog

from app.services.cache.temporary import InvalidCache
from app.services.cache.use_temporary import UseTemporaryCacheServiceExtension
from app.services.ytdlp import (
    BaseExtractionMode,
    ChannelExtractionMode,
    YtdlpInfoExtractor,
)
from app.utils.datetime import constant_datetime

from .publish_dates import YoutubePublishDateService

logger = structlog.get_logger(__name__)
_MAX_PLAYLIST_SIZE = 5000
_UNAVAILABLE_TITLES = {"[Private video]", "[Deleted video]"}
_NOT_PUBLISHED = {"is_live", "is_upcoming"}


class _VideoDateMode(BaseExtractionMode):
    # Age-restricted and members-only videos have no formats but do have a date.
    opts: ClassVar[dict[str, Any]] = {
        **BaseExtractionMode.opts,
        "ignore_no_formats_error": True,
    }


class YoutubePlaylistService(UseTemporaryCacheServiceExtension):
    _video_storage_time = timedelta(days=30)

    @classmethod
    async def get_newest_videos(
        cls, url: str, first_videos: list[dict[str, Any]], max_videos: int
    ) -> list[dict[str, Any]]:
        """Return the newest videos; the playlist's author decides its order.

        ``first_videos`` are fully extracted already and are not requested again.
        """
        playlist = await YtdlpInfoExtractor.extract_channel_videos_info(
            url, ChannelExtractionMode(), _MAX_PLAYLIST_SIZE
        )
        videos = {_video_key(video): video for video in first_videos}
        for listed in _select_candidates(playlist["entries"], max_videos):
            if _video_key(listed) in videos:
                continue
            video = await cls._get_dated_video(listed)
            if video is not None:
                videos[_video_key(listed)] = video

        return sorted(
            videos.values(),
            key=lambda video: (
                YoutubePublishDateService.resolve(video, {}) or constant_datetime
            ),
            reverse=True,
        )[:max_videos]

    @classmethod
    async def _get_dated_video(cls, listed: dict[str, Any]) -> dict[str, Any] | None:
        # Playlists list Shorts under /shorts/; items are identified by watch links.
        url = listed["url"].replace("/shorts/", "/watch?v=")
        listed = {**listed, "url": url}
        cache_id = f"youtube_playlist_video::{_video_key(listed)}"
        try:
            return {**listed, **cls.cache.get(cache_id)}
        except InvalidCache:
            pass

        try:
            video = await YtdlpInfoExtractor.get_info(url, _VideoDateMode())
        except ValueError:
            logger.warning(
                "youtube_playlist_video_failed", video_url=url, exc_info=True
            )
            video = {}
        published_at = YoutubePublishDateService.resolve(video, {})
        if published_at is None and listed.get("timestamp") is None:
            logger.warning("youtube_playlist_video_skipped", video_url=url)
            return None
        if published_at is None:
            # Not cached, so the next parse asks for the exact date again.
            logger.warning("youtube_playlist_video_date_approximate", video_url=url)
            return listed

        details = {"timestamp": published_at.timestamp()}
        cls.cache.set_with_expiry(cache_id, details, cls._video_storage_time)
        return {**listed, **details}


def _video_key(video: dict[str, Any]) -> str:
    return video.get("id") or video.get("url") or video["webpage_url"]


def _select_candidates(entries: list[Any], max_videos: int) -> list[dict[str, Any]]:
    """Choose a bounded number of entries that may be the newest.

    Listed dates are as coarse as "2 years ago". In a long tie the newest videos
    are expected at either end, because playlists usually grow at one end.
    """
    available = [
        entry
        for entry in entries
        if isinstance(entry, dict)
        and entry.get("title") not in _UNAVAILABLE_TITLES
        and entry.get("live_status") not in _NOT_PUBLISHED
    ]
    # Shorts have no listed date. The first videos are already extracted.
    undated = [entry for entry in available if entry.get("timestamp") is None]
    dated = [entry for entry in available if entry.get("timestamp") is not None]
    dated.sort(key=lambda entry: entry["timestamp"], reverse=True)

    if not dated:
        return undated[-max_videos:]
    newest = dated[:max_videos]
    cutoff = newest[-1]["timestamp"]
    newer = [entry for entry in newest if entry["timestamp"] > cutoff]
    tied = [entry for entry in dated if entry["timestamp"] == cutoff]
    return newer + tied[:max_videos] + tied[-max_videos:] + undated[-max_videos:]

from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit, urlunsplit

import structlog

from app.core.worker_kind import WorkerKind
from app.extensions.parsers.base import BaseFeed
from app.extensions.parsers.exceptions import FeedUnavailable
from app.extensions.parsers.hash import ItemLinkHashExtension
from app.serializers.feed import Item
from app.services.youtube import YoutubePublishDateService
from app.services.youtube.playlist import YoutubePlaylistService
from app.services.youtube.search import is_youtube_search_url, search_videos
from app.services.ytdlp import (
    BaseExtractionMode,
    ChannelExtractionMode,
    PlaylistExtractionMode,
)
from app.services.ytdlp.extractor import YtdlpInfoExtractor
from app.utils.datetime import constant_datetime

logger = structlog.get_logger(__name__)


class _BaseYoutubeFeed(BaseFeed):
    def _choose_extraction_mode(self, url: str) -> BaseExtractionMode:
        if "playlist" in url:
            return PlaylistExtractionMode()
        return ChannelExtractionMode()

    def _get_target_url(self) -> str:
        target_url = self.feed.url
        parsed_url = urlsplit(target_url)
        path_parts = [part for part in parsed_url.path.split("/") if part]
        is_handle_root = len(path_parts) == 1 and path_parts[0].startswith("@")
        is_channel_id_root = len(path_parts) == 2 and path_parts[0] == "channel"

        if not (is_handle_root or is_channel_id_root):
            return target_url

        videos_path = parsed_url.path.rstrip("/") + "/videos"
        return urlunsplit(parsed_url._replace(path=videos_path))


class YoutubeFeed(ItemLinkHashExtension, _BaseYoutubeFeed):
    worker_kind = WorkerKind.LIGHT
    success_result_delay = timedelta(hours=6)

    async def _parse_items(self) -> list[Item]:
        if is_youtube_search_url(self.feed.url):
            started_at = datetime.now(UTC)
            items = await search_videos(self.feed.url, started_at)
            self.retry_at = started_at + timedelta(hours=3)
            return items

        videos_url = self._get_target_url()
        extraction_mode = self._choose_extraction_mode(self.feed.url)
        is_playlist_mode = isinstance(extraction_mode, PlaylistExtractionMode)
        # Shorts have no listed date, so older ones would get the fallback date.
        is_shorts_tab = urlsplit(videos_url).path.rstrip("/").endswith("/shorts")
        max_items = 5 if is_playlist_mode or is_shorts_tab else 15

        channel_info = await YtdlpInfoExtractor.extract_channel_videos_info(
            videos_url, extraction_mode, max_items
        )
        self._validate_channel_info(channel_info)

        entries = channel_info["entries"]
        if not entries:
            return []
        is_playlist = urlsplit(videos_url).path.rstrip("/") == "/playlist"
        if is_playlist and len(entries) == max_items:
            entries = await YoutubePlaylistService.get_newest_videos(
                videos_url, entries, max_items
            )
            self._validate_channel_info({**channel_info, "entries": entries})

        channel_name = channel_info["channel"]
        channel_publish_dates = await self._get_channel_publish_dates(
            channel_info.get("channel_id")
        )

        items = []
        for video_info in entries:
            title = video_info["title"]
            video_url = video_info.get("url") or video_info["webpage_url"]

            published_at = YoutubePublishDateService.resolve(
                video_info, channel_publish_dates
            )
            if published_at is None:
                logger.warning(
                    "youtube_publish_date_fallback",
                    video_url=video_url,
                    fallback_date=constant_datetime.isoformat(),
                )
                published_at = constant_datetime

            items.append(
                Item(
                    title="YT: " + channel_name,
                    text=title,
                    date=published_at,
                    link=video_url,
                )
            )

        return items

    @staticmethod
    async def _get_channel_publish_dates(channel_id: str | None) -> dict[str, datetime]:
        if not channel_id:
            return {}
        try:
            return await YoutubePublishDateService.get_channel_publish_dates(channel_id)
        except (FeedUnavailable, ValueError):
            logger.warning(
                "youtube_channel_publish_dates_failed",
                channel_id=channel_id,
                exc_info=True,
            )
        return {}

    @staticmethod
    def _validate_channel_info(info: dict) -> None:
        if info.get("extraction_incomplete"):
            raise ValueError("YouTube extraction returned incomplete results")
        entries = info.get("entries")
        if not isinstance(entries, list):
            raise TypeError("YouTube extraction did not return an entries list")
        if not entries:
            return

        channel = info.get("channel")
        if not isinstance(channel, str) or not channel.strip():
            raise ValueError("YouTube extraction returned no channel name")
        for index, video in enumerate(entries, start=1):
            if not isinstance(video, dict):
                raise TypeError(f"YouTube extraction failed for video entry {index}")
            title = video.get("title")
            if not isinstance(title, str) or not title.strip():
                raise ValueError(f"YouTube video entry {index} has no title")
            link = video.get("url") or video.get("webpage_url")
            if not isinstance(link, str) or not link.strip():
                raise ValueError(f"YouTube video entry {index} has no usable link")

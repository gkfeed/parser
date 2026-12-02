import asyncio
import re
from datetime import UTC, datetime
from typing import Any

import structlog

from app.extensions.parsers.exceptions import FeedUnavailable
from app.extensions.parsers.hash import ItemLinkHashExtension
from app.serializers.feed import Item
from app.services.dzen import channel_videos, resolve_channel, video_description

logger = structlog.get_logger(__name__)


class DzenFeed(ItemLinkHashExtension):
    async def _parse_items(self) -> list[Item]:
        url = self.feed.url
        channel = await resolve_channel(url)
        try:
            videos = await channel_videos(url, channel, "long_video")
            video_channel, video_items = self._channel_items(
                videos, "gif", "video/watch"
            )
            shorts = await channel_videos(url, channel, "short_video")
            short_channel, short_items = self._channel_items(
                shorts, "short_video_compact", "shorts"
            )
            if video_channel != short_channel:
                raise ValueError("Channel identity changed")
        except (KeyError, TypeError, ValueError, OverflowError, OSError) as error:
            raise FeedUnavailable(url, "invalid_channel_response") from error

        items = {item.link: item for item in [*video_items, *short_items]}
        ordered = sorted(
            items.values(), key=lambda item: (item.date, item.link), reverse=True
        )
        semaphore = asyncio.Semaphore(5)

        async def add_description(item: Item) -> None:
            try:
                async with semaphore:
                    description = await video_description(item.link)
            except FeedUnavailable:
                logger.warning(
                    "dzen_video_description_unavailable", video_url=item.link
                )
                return
            if description and description not in item.text:
                item.text += "\n\n" + description

        await asyncio.gather(*(add_description(item) for item in ordered))
        return ordered

    @classmethod
    def _channel_items(
        cls, data: dict, expected_type: str, path: str
    ) -> tuple[str, list[Item]]:
        channel = data["channel"]
        if channel["status"] != "ok":
            raise ValueError("Channel unavailable")

        source = channel["source"]
        channel_id = source["publisher_id"]
        channel_name = source["title"]
        entries = data["feedData"]["items"]
        if (
            not isinstance(channel_id, str)
            or not channel_id
            or not isinstance(channel_name, str)
            or not channel_name.strip()
            or not isinstance(entries, list)
        ):
            raise ValueError("Invalid channel data")

        return channel_id, [
            cls._item(entry, expected_type, path, channel_id, channel_name)
            for entry in entries
            if entry["type"] != "suites_carousel"
        ]

    @staticmethod
    def _item(
        entry: dict[str, Any],
        expected_type: str,
        path: str,
        channel_id: str,
        channel_name: str,
    ) -> Item:
        if entry["type"] != expected_type or entry["sourceId"] != channel_id:
            raise ValueError("Unexpected channel item")
        video_id = entry["id"]
        title = entry["title"]
        if (
            not isinstance(video_id, str)
            or not re.fullmatch(r"[0-9a-f]{24}", video_id)
            or not isinstance(title, str)
        ):
            raise ValueError("Invalid video")
        date = datetime.fromtimestamp(int(entry["publicationDate"]), UTC)
        description = entry.get("text")
        text = title.strip() or "Ролик"
        description = description.strip() if isinstance(description, str) else ""
        if description and description != text:
            text += "\n\n" + description
        return Item(
            title=f"Дзен: {channel_name}",
            text=text,
            date=date,
            link=f"https://dzen.ru/{path}/{video_id}",
        )

import asyncio
import re
from datetime import UTC, datetime
from typing import Any

from app.extensions.parsers.exceptions import FeedUnavailable
from app.extensions.parsers.hash import ItemLinkHashExtension
from app.serializers.feed import Item
from app.services.dzen import channel_videos, video_description


class DzenFeed(ItemLinkHashExtension):
    async def _parse_items(self) -> list[Item]:
        items: dict[str, Item] = {}
        channel_id = None
        for content_type in ("long_video", "short_video"):
            data = await channel_videos(self.feed.url, content_type)
            try:
                channel = data["channel"]
                if channel["status"] != "ok":
                    raise ValueError("Channel unavailable")
                source = channel["source"]
                current_id = source["publisher_id"]
                channel_name = source["title"]
                entries = data["feedData"]["items"]
                if (
                    not isinstance(current_id, str)
                    or not current_id
                    or not isinstance(channel_name, str)
                    or not channel_name.strip()
                    or not isinstance(entries, list)
                ):
                    raise ValueError("Invalid channel data")
                if channel_id is not None and channel_id != current_id:
                    raise ValueError("Channel identity changed")
                channel_id = current_id
                for entry in entries:
                    item = self._item(entry, content_type, current_id, channel_name)
                    if item:
                        items[item.link] = item
            except (KeyError, TypeError, ValueError, OverflowError, OSError) as error:
                raise FeedUnavailable(
                    self.feed.url, "invalid_channel_response"
                ) from error
        ordered = sorted(
            items.values(), key=lambda item: (item.date, item.link), reverse=True
        )
        semaphore = asyncio.Semaphore(5)

        async def add_description(item: Item) -> None:
            async with semaphore:
                description = await video_description(item.link)
            if description and description not in item.text:
                item.text += "\n\n" + description

        await asyncio.gather(*(add_description(item) for item in ordered))
        return ordered

    @staticmethod
    def _item(
        entry: dict[str, Any], content_type: str, channel_id: str, channel_name: str
    ) -> Item | None:
        kind = entry["type"]
        if kind == "suites_carousel":
            return None
        expected = "gif" if content_type == "long_video" else "short_video_compact"
        if kind != expected or entry["sourceId"] != channel_id:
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
        path = "video/watch" if content_type == "long_video" else "shorts"
        description = entry.get("text")
        text = title.strip() or "Ролик"
        if (
            isinstance(description, str)
            and description.strip()
            and description.strip() != text
        ):
            text += "\n\n" + description.strip()
        return Item(
            title=f"Дзен: {channel_name}",
            text=text,
            date=date,
            link=f"https://dzen.ru/{path}/{video_id}",
        )

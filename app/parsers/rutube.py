import re
from html import escape

from app.extensions.parsers.base import BaseFeed
from app.extensions.parsers.hash import ItemLinkHashExtension
from app.serializers.feed import Item
from app.services.rutube import RutubeClient
from app.utils.datetime import constant_datetime, parse_datetime


class RutubeFeed(ItemLinkHashExtension, BaseFeed):
    async def _parse_items(self) -> list[Item]:
        videos = await RutubeClient(self.feed.url).videos()
        items = []
        seen = set()
        for video in videos:
            video_id = video.get("id")
            title = video.get("title")
            if not isinstance(video_id, str) or not re.fullmatch(
                r"[a-f0-9]{32}", video_id
            ):
                raise ValueError("Invalid RuTube video ID")
            if not isinstance(title, str) or not title.strip():
                raise ValueError("Missing RuTube video title")
            if video_id in seen:
                continue
            seen.add(video_id)
            date = video.get("publication_ts") or video.get("created_ts")
            if date is not None and (not isinstance(date, str) or not date.strip()):
                raise ValueError("Invalid RuTube video date")
            description = video.get("description") or ""
            if not isinstance(description, str):
                raise TypeError("Invalid RuTube video description")
            text = escape(title)
            if description:
                text += "<br><br>" + escape(description).replace("\n", "<br>")
            items.append(
                Item(
                    title=title,
                    text=text,
                    date=parse_datetime(date) if date else constant_datetime,
                    link=f"https://rutube.ru/video/{video_id}/",
                )
            )
        return items

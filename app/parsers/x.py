import asyncio
import re
from datetime import timedelta
from typing import override
from urllib.parse import urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup, Tag

from app.extensions.parsers.exceptions import FeedUnavailable
from app.parsers.web import WebFeed
from app.serializers.feed import Item
from app.services.rss import RSSParser
from app.utils.datetime import parse_datetime
from app.utils.html import require_tag, required_text


class XFeed(WebFeed):
    success_result_delay = timedelta(minutes=15)
    empty_result_delay = success_result_delay
    # RSSHub sometimes does not answer, and a worker runs one task at a time.
    request_timeout = 20.0

    def _username(self) -> str:
        url = urlsplit(self.feed.url)
        username = url.path.removeprefix("/").removesuffix("/").lower()
        if (
            url.scheme not in {"http", "https"}
            or url.netloc.lower().removeprefix("www.") not in {"x.com", "twitter.com"}
            or not re.fullmatch(r"[a-z0-9_]{1,15}", username)
        ):
            raise FeedUnavailable(self.feed.url, "invalid_x_profile_url")
        return username

    @property
    def feed_url(self) -> str:
        return f"https://rsshub.rss.tips/twitter/user/{self._username()}"

    @property
    async def _posts(self) -> list[Tag]:
        try:
            async with asyncio.timeout(self.request_timeout):
                content = await RSSParser.fetch_bytes(self.feed_url)
        except TimeoutError as exc:
            raise FeedUnavailable(self.feed.url, "http_request_failed") from exc
        # BeautifulSoup recovers truncated XML, which could look like an empty feed.
        try:
            root = ElementTree.fromstring(content)
        except (ElementTree.ParseError, LookupError, ValueError) as exc:
            raise FeedUnavailable(self.feed.url, "invalid_x_xml") from exc
        profile = root.findtext("channel/link", "").rstrip("/").lower()
        if root.tag != "rss" or profile != f"https://x.com/{self._username()}":
            raise FeedUnavailable(self.feed.url, "invalid_x_channel")
        return BeautifulSoup(content, "xml").select("rss > channel > item")

    @override
    async def _parse_items(self) -> list[Item]:
        username = self._username()
        posts: dict[str, Item] = {}
        for post in await self._posts:
            match = re.fullmatch(
                rf"https://(?:x|twitter)\.com/{username}/status/([0-9]+)",
                self._field(post, "link"),
                re.IGNORECASE,
            )
            if not match:
                raise FeedUnavailable(self.feed.url, "invalid_x_post_url")
            post_id = match[1]
            link = f"https://x.com/{username}/status/{post_id}"
            title = post.find("title")
            posts[post_id] = Item(
                guid=post_id,
                link=link,
                title=(title.get_text(strip=True) if title else "") or f"@{username}",
                date=parse_datetime(self._field(post, "pubDate")),
                text=self._post_text(self._field(post, "description"), link),
            )
        return sorted(posts.values(), key=lambda post: post.date, reverse=True)[:30]

    @staticmethod
    def _field(post: Tag, name: str) -> str:
        return required_text(require_tag(post.find(name), name), name)

    @staticmethod
    def _post_text(text: str, permalink: str) -> str:
        soup = BeautifulSoup(text, "html.parser")
        for video in soup.select("video:not([src]), video[src='']"):
            link = soup.new_tag("a", href=permalink)
            if poster := video.get("poster"):
                link.append(soup.new_tag("img", src=str(poster)))
            link.append("Открыть видео в X")
            video.replace_with(link)
        return str(soup)

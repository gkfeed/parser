import re
from datetime import timedelta
from typing import override
from urllib.parse import urlsplit

from app.extensions.parsers.base import BaseFeed
from app.extensions.parsers.exceptions import FeedUnavailable
from app.serializers.feed import Item
from app.services.boosty import BOOSTY_AUTHOR_PATTERN, BoostyClient
from app.services.hash import HashService


class BoostyFeed(BaseFeed):
    success_result_delay = timedelta(hours=1)

    @override
    async def _parse_items(self) -> list[Item]:
        posts = await BoostyClient.get_video_posts(self._author())
        return [
            Item(
                title=post.title,
                text="",
                date=post.published_at,
                link=f"https://boosty.to/{post.author}/posts/{post.id}",
                guid=post.id,
                hash=HashService.hash_str(post.id),
            )
            for post in posts
        ]

    def _author(self) -> str:
        try:
            url = urlsplit(self.feed.url)
        except ValueError as exc:
            raise FeedUnavailable(self.feed.url, "boosty_invalid_author_url") from exc

        if url.scheme not in {"http", "https"} or url.netloc.lower() not in {
            "boosty.to",
            "www.boosty.to",
        }:
            raise FeedUnavailable(self.feed.url, "boosty_invalid_author_url")
        author = url.path.removeprefix("/").removesuffix("/")
        if not re.fullmatch(BOOSTY_AUTHOR_PATTERN, author):
            raise FeedUnavailable(self.feed.url, "boosty_invalid_author_url")
        return author

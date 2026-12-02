from urllib.parse import urlsplit

from app.serializers.feed import Item

from .web import WebFeed


class GithubFeed(WebFeed):
    async def _parse_items(self) -> list[Item]:
        url = urlsplit(self.feed.url)
        parts = url.path.strip("/").split("/")
        if (
            url.scheme not in ("http", "https")
            or url.netloc.lower() != "github.com"
            or len(parts) != 2
            or not all(parts)
        ):
            raise ValueError("GitHub feed requires a repository URL")
        return await super()._parse_items()

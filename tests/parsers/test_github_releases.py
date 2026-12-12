from datetime import UTC

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from app.core.parsers import create_parser
from app.parsers.github import GithubFeed
from app.serializers.feed import Feed
from app.services.http import HttpService

from . import fetch_items  # noqa

REPOSITORIES = ("yt-dlp/yt-dlp", "astral-sh/uv")
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom">
<id>tag:github.com,2008:Repository/1/releases</id>
<entry><id>tag:github.com,2008:Repository/1/v1</id>
<title>Version 1</title><link rel="self" href="https://example.com/feed"/>
<link rel="alternate" href="https://github.com/example/project/releases/tag/v1"/>
<published>2026-10-22T10:00:00+02:00</published>
<updated>2026-10-23T12:00:00Z</updated>
<content type="html">&lt;p&gt;Release &amp;amp; notes&lt;/p&gt;</content>
</entry></feed>"""


@pytest.mark.parametrize(
    "fetch_items",
    [
        {"type": "github", "parser": GithubFeed, "url": f"https://github.com/{repo}/"}
        for repo in REPOSITORIES
    ],
    indirect=True,
)
async def test_public_github_releases(fetch_items):  # noqa: F811
    assert fetch_items
    assert all(
        item.title and item.guid and item.date.tzinfo == UTC for item in fetch_items
    )
    assert all("/releases/tag/" in item.link for item in fetch_items)
    assert any("<p>" in item.text for item in fetch_items)


@pytest.mark.integration
async def test_edited_release_keeps_its_identity(monkeypatch):
    responses = iter([ATOM, ATOM.replace(b"Release &amp;amp; notes", b"Edited notes")])

    async def get_release(_request):
        return web.Response(body=next(responses), content_type="application/atom+xml")

    app = web.Application()
    app.router.add_get("/example/project/releases.atom", get_release)
    get_response = HttpService.get_response
    async with TestServer(app) as server:

        async def route_to_server(url: str):
            return await get_response(
                str(server.make_url(url.removeprefix("https://github.com")))
            )

        monkeypatch.setattr(HttpService, "get_response", route_to_server)
        parser = create_parser(
            Feed(
                id=1,
                title="Releases",
                type="github",
                url="https://github.com/example/project",
            )
        )
        (original,) = await parser.items
        (edited,) = await parser.items

    assert original.title == "Version 1"
    assert original.link == "https://github.com/example/project/releases/tag/v1"
    assert original.text == "<p>Release &amp; notes</p>"
    assert original.date.isoformat() == "2026-10-22T08:00:00+00:00"
    assert edited.text != original.text
    assert original.hash and original.hash == edited.hash

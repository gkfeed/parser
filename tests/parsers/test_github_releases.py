from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

import pytest

from app.parsers.web import WebFeed
from app.serializers.feed import Feed
from app.services.rss import RSSParser

pytestmark = pytest.mark.integration

ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom">
<entry><id>tag:github.com,2008:Repository/1/v1</id>
<title>Version 1</title><link rel="self" href="https://example.com/feed"/>
<link rel="alternate" href="https://github.com/example/project/releases/tag/v1"/>
<published>2026-10-22T10:00:00+02:00</published>
<updated>2026-10-23T12:00:00Z</updated>
<content type="html">&lt;p&gt;Release &amp;amp; notes&lt;/p&gt;</content>
</entry></feed>"""


@pytest.fixture
def atom_server():
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            body = (
                ATOM.replace(b"Release &amp;amp; notes", b"Edited notes")
                if self.path == "/edited"
                else ATOM
            )
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


async def test_atom_release_content_dates_and_identity(atom_server):
    original = RSSParser.items_from_feed(
        await RSSParser.parse_feed(atom_server, atom=True)
    )
    edited = RSSParser.items_from_feed(
        await RSSParser.parse_feed(atom_server + "/edited", atom=True)
    )
    parser = WebFeed(Feed(id=1, title="Releases", type="web", url=atom_server), {})
    original = await parser.apply_hashes(original)
    edited = await parser.apply_hashes(edited)
    assert original[0].title == "Version 1"
    assert original[0].link == "https://github.com/example/project/releases/tag/v1"
    assert original[0].text == "<p>Release &amp; notes</p>"
    assert original[0].date.isoformat() == "2026-10-22T08:00:00+00:00"
    assert original[0].hash == edited[0].hash
    assert original[0].text != edited[0].text


@pytest.mark.parametrize(
    "url",
    [
        "https://github.com/yt-dlp/yt-dlp",
        "https://github.com/yt-dlp/yt-dlp/releases.atom",
        "https://github.com/astral-sh/uv/releases",
    ],
)
async def test_public_github_releases(url):
    parser = WebFeed(Feed(id=1, title="Releases", type="web", url=url), {})
    items = await parser.apply_hashes(await parser.items)
    assert items
    assert all(
        item.title and item.link and item.guid and item.hash and item.date
        for item in items
    )
    assert all("/releases/tag/" in item.link for item in items)
    assert any(item.text for item in items)
    assert len({item.hash for item in items}) == len(items)

from collections.abc import Awaitable, Callable
from pathlib import Path

import pytest
from bs4 import BeautifulSoup
from bs4.element import NavigableString

from app.parsers.reddit import RedditFeed
from app.serializers.feed import Feed, Item
from app.services.redlib import RedlibClient
from app.services.url_ranker import URLRanker

FEED_URL = "https://www.reddit.com/r/selfhosted"
SIGNATURE = "r/selfhosted"

type FetchPost = Callable[..., Awaitable[Item]]


@pytest.fixture
def fetch_post(tmp_path: Path) -> FetchPost:
    """Parse a Redlib listing with one post, served by a local mirror."""

    async def fetch(
        body: str, *, title: str = "Post title", url: str = FEED_URL
    ) -> Item:
        page = f"""
            <html><head><title>r/selfhosted - Redlib</title></head><body>
            <div id="posts"><div class="post" id="abc123">
              <p class="post_header"><span class="created"
                title="Dec 30 2026, 10:00:00 UTC">1h ago</span></p>
              <h2 class="post_title">
                <a href="/r/selfhosted/comments/abc123/post/">{title}</a></h2>
              {body}
              <div class="post_footer"><a class="post_comments"
                href="/r/selfhosted/comments/abc123/post/">5 comments</a></div>
            </div></div></body></html>"""

        async def fetch_page(_url: str) -> bytes:
            return page.encode()

        async def fetch_instances(_url: str) -> bytes:
            return b'{"instances": [{"url": "https://redlib.example"}]}'

        feed = RedditFeed(Feed(id=1, title="Reddit", type="reddit", url=url))
        feed._redlib_client = RedlibClient(
            fetch_page,
            fetch_instances=fetch_instances,
            url_ranker=URLRanker(str(tmp_path / "ranks.json")),
        )
        (item,) = await feed.items
        return item

    return fetch


def post_body(content: str) -> str:
    return (
        '<div class="post_body post_preview"><!-- SC_OFF -->'
        f'<div class="md">{content}\n</div><!-- SC_ON --></div>'
    )


def rendered_lines(item: Item) -> list[str]:
    """Return the non-blank lines a reader sees, without the signature."""
    soup = BeautifulSoup(item.text, "html.parser")
    for br in soup.find_all("br"):
        br.replace_with(NavigableString("\n"))
    lines = [line.rstrip() for line in soup.get_text().splitlines() if line.strip()]
    assert lines.pop() == SIGNATURE
    return lines


@pytest.mark.parametrize(
    ("content", "lines"),
    [
        pytest.param(
            "<p>I boot from a USB stick.</p>\n\n<p>In this version it fails.</p>",
            ["I boot from a USB stick.", "In this version it fails."],
            id="paragraphs",
        ),
        pytest.param(
            "<h1>Setup</h1>\n<p>Hardware:</p>\n"
            "<ul>\n<li>Raspberry Pi</li>\n<li>SSD</li>\n</ul>",
            ["Setup", "Hardware:", "Raspberry Pi", "SSD"],
            id="heading-and-tight-list",
        ),
        pytest.param(
            "<ol>\n<li><p>First</p>\n<p>More</p></li>\n<li><p>Second</p></li>\n</ol>",
            ["First", "More", "Second"],
            id="loose-list",
        ),
        pytest.param(
            "<ul>\n<li>Media\n<ul>\n<li>Jellyfin</li>\n</ul>tail</li>\n"
            "<li>Backup</li>\n</ul>",
            ["Media", "Jellyfin", "tail", "Backup"],
            id="nested-list",
        ),
        pytest.param(
            "<blockquote>\n<p>Quoted</p>\n<blockquote><p>Deeper</p></blockquote>\n"
            "</blockquote>\n<p>Reply</p>",
            ["Quoted", "Deeper", "Reply"],
            id="blockquotes",
        ),
        pytest.param(
            "Loose <strong>text</strong><p>Paragraph</p>after",
            ["Loose text", "Paragraph", "after"],
            id="loose-text",
        ),
        pytest.param(
            '<p>Use <a href="https://example.com">Docker</a>, <em>un</em>believable '
            "<code>ls</code>.\nSame paragraph<br/>next line</p>",
            ["Use Docker, unbelievable ls. Same paragraph", "next line"],
            id="inline-tags",
        ),
        pytest.param(
            "<p>Set a &lt;b&gt;tag&lt;/b&gt; &amp;amp; run</p>\n"
            "<pre><code>a &lt; b &amp;&amp; c\n</code></pre>",
            ["Set a <b>tag</b> &amp; run", "a < b && c"],
            id="escaped-markup",
        ),
    ],
)
async def test_post_text_keeps_every_block_once(
    fetch_post: FetchPost, content: str, lines: list[str]
) -> None:
    assert rendered_lines(await fetch_post(post_body(content))) == lines


async def test_post_text_separates_table_rows_and_cells(fetch_post: FetchPost) -> None:
    item = await fetch_post(
        post_body(
            "<table><thead>\n<tr>\n<th>App</th>\n<th>Port</th>\n</tr>\n</thead>"
            "<tbody>\n<tr>\n<td>Immich</td>\n<td><code>2283</code></td>\n</tr>\n"
            "</tbody></table>"
        )
    )

    header, row = rendered_lines(item)

    assert [word for word in header.split() if word.isalnum()] == ["App", "Port"]
    assert [word for word in row.split() if word.isalnum()] == ["Immich", "2283"]


async def test_code_block_keeps_lines_and_indentation(fetch_post: FetchPost) -> None:
    code = "services:\n  web:\n    image: nginx"

    item = await fetch_post(
        post_body(f"<p>Compose:</p>\n<pre><code>{code}\n</code></pre>\n<p>Done</p>")
    )

    # Browsers collapse newlines and indentation everywhere outside <pre>.
    pre = BeautifulSoup(item.text, "html.parser").pre
    assert pre is not None
    assert pre.get_text().rstrip() == code
    assert rendered_lines(item) == ["Compose:", *code.splitlines(), "Done"]


@pytest.mark.parametrize(
    "body",
    ["", '<div class="post_body post_preview"></div>', post_body("<p> </p>")],
    ids=["missing", "empty", "blank"],
)
async def test_post_without_text_falls_back_to_escaped_title(
    fetch_post: FetchPost, body: str
) -> None:
    item = await fetch_post(body, title="Is &lt;b&gt; &amp; &lt;i&gt; ok?")

    assert item.title == "Is <b> & <i> ok?"
    assert rendered_lines(item) == [item.title]


@pytest.mark.parametrize("url", [FEED_URL, f"{FEED_URL}/"])
async def test_signature_names_the_subreddit(fetch_post: FetchPost, url: str) -> None:
    item = await fetch_post(post_body("<p>Text</p>"), url=url)

    assert rendered_lines(item) == ["Text"]

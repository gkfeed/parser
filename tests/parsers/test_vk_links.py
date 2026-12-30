from datetime import timedelta

import pytest

from app.parsers.vk import VkFeed
from app.serializers.feed import Feed


@pytest.mark.parametrize(
    ("post_html", "link"),
    [
        pytest.param(
            '<div data-testid="post" data-post-id="1_2442097">'
            '<a data-testid="post_date_block_preview" href="/wall1_2442097">'
            "28 Dec 2026</a></div>",
            "https://vk.com/wall1_2442097",
            id="personal-page",
        ),
        pytest.param(
            '<div data-testid="post" data-post-id="-28905875_36375662">'
            '<a data-testid="post_date_block_preview" '
            'href="/wall-28905875_36375662">28 Dec 2026</a></div>',
            "https://vk.com/wall-28905875_36375662",
            id="community",
        ),
        pytest.param(
            '<div class="wall_post_cont" id="wpt-28905875_36375662">'
            '<div class="wall_post_text">Post</div></div>',
            "https://vk.com/wall-28905875_36375662",
            id="legacy-with-minus",
        ),
        pytest.param(
            '<div class="wall_post_cont" id="wpt28905875_36375662">'
            '<div class="wall_post_text">Post</div></div>',
            "https://vk.com/wall-28905875_36375662",
            id="legacy-without-minus",
        ),
    ],
)
async def test_vk_post_link(post_html: str, link: str) -> None:
    url = "https://vk.com/example"
    feed = VkFeed(Feed(id=1, title="VK", type="vk", url=url))
    page = f'<html><body><div id="page-wall">{post_html}</div></body></html>'
    feed.cache.set_with_expiry(url, page.encode(), timedelta(hours=1))

    (item,) = await feed.items

    assert item.link == link

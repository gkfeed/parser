from datetime import timedelta

import pytest

from app.parsers import Parser


@pytest.mark.parametrize(
    ("has_items", "delay"),
    [(True, timedelta(hours=6)), (False, timedelta(hours=1))],
)
def test_youtube_polling_delay(has_items: bool, delay: timedelta) -> None:
    policy = Parser.YT.value.scheduling_policy

    assert policy.delay_for_result(has_items=has_items) == delay

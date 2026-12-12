from datetime import UTC, datetime, timedelta
from time import sleep

import fakeredis
import pytest

from app.services.cache import CacheService
from app.services.cache.storage.redis import RedisStorage
from app.services.cache.temporary import InvalidCache, TemporaryCacheService

pytestmark = pytest.mark.integration


def test_temporary_cache_expires_both_redis_keys():
    client = fakeredis.FakeRedis()
    cache = TemporaryCacheService[bytes](RedisStorage(client=client))

    cache.set_with_expiry("page", b"html", timedelta(minutes=5))
    expiry = cache.get_expiry("page")
    assert expiry is not None
    assert cache.has_valid_cache("page")
    assert cache.get("page") == b"html"
    deadline = client.pexpiretime("page")
    assert deadline == client.pexpiretime("page__timestamp")
    assert 0 <= deadline - expiry.timestamp() * 1_000 < 1

    cache.set_with_expiry("page", b"html", timedelta(milliseconds=50))
    sleep(0.1)

    assert client.exists("page", "page__timestamp") == 0
    assert cache.get_expiry("page") is None
    assert not cache.has_valid_cache("page")
    with pytest.raises(InvalidCache):
        cache.get("page")


def test_temporary_cache_can_refresh_and_invalidate_legacy_redis_entries():
    client = fakeredis.FakeRedis()
    storage = RedisStorage(client=client)
    plain = CacheService(storage)
    cache = TemporaryCacheService[bytes](storage)
    old_expiry = datetime.now(UTC) + timedelta(minutes=1)
    plain.set("page", b"old html")
    plain.set("page__timestamp", old_expiry.timestamp())
    plain.set("permanent", b"plain value")

    assert cache.get("page") == b"old html"
    assert cache.get_expiry("page") == old_expiry

    cache.set_with_expiry("page", b"new html", timedelta(minutes=5))
    assert cache.get("page") == b"new html"
    assert client.pexpiretime("page") > old_expiry.timestamp() * 1_000
    assert client.pexpiretime("page") == client.pexpiretime("page__timestamp")

    cache.set_with_expiry("page", b"unused", timedelta())
    assert client.exists("page", "page__timestamp") == 0
    assert cache.get_expiry("page") is None
    assert plain.get("permanent") == b"plain value"
    assert client.ttl("permanent") == -1

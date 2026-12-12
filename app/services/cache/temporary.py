from datetime import UTC, datetime, timedelta
from typing import TypeVar

from . import CacheService

_T = TypeVar("_T")


class InvalidCache(Exception):
    """The temporary cache entry is missing or expired."""


class TemporaryCacheService(CacheService[_T]):
    def set_with_expiry(self, id: str, data: _T, storage_time: timedelta) -> None:
        expire_at = datetime.now(UTC) + storage_time
        self._storage.set_many(
            {f"{id}__timestamp": expire_at.timestamp(), id: data}, expire_at=expire_at
        )

    def get(self, id: str) -> _T:
        entry = self._storage.get_many(f"{id}__timestamp", id)
        if entry is None:
            raise InvalidCache
        timestamp, data = entry
        if datetime.now(UTC).timestamp() < timestamp:
            return data
        raise InvalidCache

    def has_valid_cache(self, id: str) -> bool:
        try:
            self.get(id)
        except InvalidCache:
            return False
        return True

    def get_expiry(self, id: str) -> datetime | None:
        try:
            timestamp = self._storage.get(f"{id}__timestamp")
        except ValueError:
            return None
        return datetime.fromtimestamp(timestamp, UTC)

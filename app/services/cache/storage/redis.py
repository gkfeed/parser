import pickle
from datetime import UTC, datetime
from math import ceil
from typing import Any, cast

import redis

from app.configs.env import REDIS_HOST

from ._base import BaseStorage


class RedisStorage(BaseStorage):
    def __init__(self, client: redis.Redis | None = None) -> None:
        self.__client = client or redis.Redis(host=REDIS_HOST)

    def get(self, id: str) -> Any:
        value = self.__client.get(id)
        if value is None:
            raise ValueError("No such index: " + id)
        return pickle.loads(cast(bytes, value))

    def set(self, id: str, data: Any) -> None:
        self.__client.set(id, pickle.dumps(data))

    def get_many(self, *ids: str) -> list[Any] | None:
        values = cast(list[bytes | None], self.__client.mget(ids))
        result = []
        for value in values:
            if value is None:
                return None
            result.append(pickle.loads(value))
        return result

    def set_many(self, values: dict[str, Any], *, expire_at: datetime) -> None:
        if expire_at <= datetime.now(UTC):
            self.__client.delete(*values)
            return

        # Both keys get the same deadline, even when EXEC crosses a millisecond.
        deadline = ceil(expire_at.timestamp() * 1_000)
        with self.__client.pipeline(transaction=True) as transaction:
            for id, data in values.items():
                transaction.set(id, pickle.dumps(data), pxat=deadline)
            transaction.execute()

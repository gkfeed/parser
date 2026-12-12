import pickle
from math import ceil
from time import time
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
        if None in values:
            return None
        return [pickle.loads(value) for value in cast(list[bytes], values)]

    def set_many(self, values: dict[str, Any], *, expire_at: float) -> None:
        if expire_at <= time():
            self.__client.delete(*values)
            return

        deadline = ceil(expire_at * 1_000)
        with self.__client.pipeline(transaction=True) as transaction:
            for id, data in values.items():
                transaction.set(id, pickle.dumps(data), pxat=deadline)
            transaction.execute()

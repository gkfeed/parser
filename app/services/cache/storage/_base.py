from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any


class BaseStorage(ABC):
    @abstractmethod
    def get(self, id: str) -> Any:
        pass

    @abstractmethod
    def set(self, id: str, data: Any) -> None:
        pass

    def get_many(self, *ids: str) -> list[Any] | None:
        """Return values in order, or None if any key is missing."""
        try:
            return [self.get(id) for id in ids]
        except ValueError:
            return None

    def set_many(self, values: dict[str, Any], *, expire_at: datetime) -> None:
        for id, data in values.items():
            self.set(id, data)

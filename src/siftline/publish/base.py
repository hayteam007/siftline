"""Publisher interface: delivers important items to a destination."""
from __future__ import annotations

from abc import ABC, abstractmethod

from ..scoring import ScoredItem


class Publisher(ABC):
    @abstractmethod
    def publish(self, scored: ScoredItem) -> None:
        """Deliver one item. Raise on failure so the item is retried next cycle."""

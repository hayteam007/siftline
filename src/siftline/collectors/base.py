"""Collector interface: every platform implements ``Collector``."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List

from ..models import NewsItem


class Collector(ABC):
    """Fetches the latest items from one platform/source."""

    #: short machine name, e.g. "rss", "reddit", "hackernews"
    name: str = "base"

    @abstractmethod
    def collect(self) -> List[NewsItem]:
        """Return the currently available items (newest first if possible)."""

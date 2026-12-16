"""Seen-item store: remembers which fingerprints were already processed."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Iterable, List

from ..models import NewsItem


class SeenStore(ABC):
    @abstractmethod
    def has(self, fingerprint: str) -> bool:
        """True if ``fingerprint`` was marked seen before."""

    @abstractmethod
    def add_many(self, fingerprints: Iterable[str]) -> None:
        """Mark fingerprints as seen (idempotent)."""

    def add(self, fingerprint: str) -> None:
        self.add_many([fingerprint])

    def filter_new(self, items: Iterable[NewsItem]) -> List[NewsItem]:
        """Return items not seen before, also dropping duplicates within ``items``.

        This does not mark anything as seen; callers mark items once they are
        fully processed so a crash mid-cycle does not lose them.
        """
        out: List[NewsItem] = []
        batch: set[str] = set()
        for item in items:
            fp = item.fingerprint
            if fp in batch or self.has(fp):
                continue
            batch.add(fp)
            out.append(item)
        return out

    def prune(self, older_than_seconds: float) -> int:
        """Forget entries older than ``older_than_seconds``; returns how many.

        Stores that do not track age keep everything and return 0.
        """
        return 0

    def close(self) -> None:  # pragma: no cover - trivial default
        pass

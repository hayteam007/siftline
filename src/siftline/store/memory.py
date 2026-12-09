from __future__ import annotations

from typing import Iterable

from .base import SeenStore


class MemorySeenStore(SeenStore):
    """Process-local store, useful for tests and one-off runs."""

    def __init__(self) -> None:
        self._seen: set[str] = set()

    def has(self, fingerprint: str) -> bool:
        return fingerprint in self._seen

    def add_many(self, fingerprints: Iterable[str]) -> None:
        self._seen.update(fingerprints)

    def __len__(self) -> int:
        return len(self._seen)

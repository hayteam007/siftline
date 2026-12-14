from __future__ import annotations

import sys
from typing import List, Optional, TextIO

from ..scoring import ScoredItem
from .base import Publisher


class MemoryPublisher(Publisher):
    """Keeps published items in a list; used by tests."""

    def __init__(self) -> None:
        self.published: List[ScoredItem] = []

    def publish(self, scored: ScoredItem) -> None:
        self.published.append(scored)


class StdoutPublisher(Publisher):
    """Prints one line per item; handy for dry runs before Telegram is wired up."""

    def __init__(self, stream: Optional[TextIO] = None) -> None:
        self._stream = stream

    def publish(self, scored: ScoredItem) -> None:
        stream = self._stream or sys.stdout
        item = scored.item
        print(f"[{scored.score:.2f}] {item.title} — {item.url} ({item.source})", file=stream)

"""Scorer interface: decides how important each new item is."""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import List, Sequence

from ..models import NewsItem


@dataclass(frozen=True)
class ScoredItem:
    """A ``NewsItem`` with an importance score in ``[0, 1]``."""

    item: NewsItem
    score: float
    reason: str = ""
    summary: str = ""

    def __post_init__(self) -> None:
        if not 0.0 <= self.score <= 1.0:
            raise ValueError(f"score must be between 0 and 1, got {self.score}")


class Scorer(ABC):
    """Scores a batch of items; batching lets LLM scorers share one request."""

    @abstractmethod
    def score(self, items: Sequence[NewsItem]) -> List[ScoredItem]:
        """Return one ``ScoredItem`` per input item, in the same order."""

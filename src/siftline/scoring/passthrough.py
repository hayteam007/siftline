from __future__ import annotations

from typing import List, Sequence

from ..models import NewsItem
from .base import ScoredItem, Scorer


class PassThroughScorer(Scorer):
    """Gives every item the same score; a placeholder until the LLM scorer lands."""

    def __init__(self, score: float = 1.0) -> None:
        self._score = score

    def score(self, items: Sequence[NewsItem]) -> List[ScoredItem]:
        return [ScoredItem(item=i, score=self._score, summary=i.summary) for i in items]

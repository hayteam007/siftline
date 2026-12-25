"""Heuristic importance scorer used when no LLM is available.

Combines three cheap signals into a score in ``[0, 1]``:

- a neutral base score,
- topic/keyword matches in the title and summary (configured via
  ``SIFTLINE_SCORE_KEYWORDS``), and
- engagement recorded by the collectors (HN/Reddit points and comments,
  X likes, retweets and replies), on a log scale so viral posts saturate.

It needs no network access, so it doubles as the fallback when the LLM
scorer is unavailable.
"""
from __future__ import annotations

import math
import re
from typing import Dict, List, Sequence, Tuple

from ..models import NewsItem
from .base import ScoredItem, Scorer, clamp_score
from .prompt import MAX_SUMMARY_CHARS

BASE_SCORE = 0.4
KEYWORD_BONUS = 0.2
MAX_KEYWORD_BONUS = 0.4
MAX_ENGAGEMENT_BONUS = 0.3
#: engagement total at which the engagement bonus saturates
ENGAGEMENT_SATURATION = 1000.0

#: weights for engagement counters stored in ``NewsItem.extra``
_ENGAGEMENT_WEIGHTS: Dict[str, float] = {
    "score": 1.0,  # HN points / Reddit score
    "likes": 1.0,
    "retweets": 2.0,
    "comments": 1.5,
    "replies": 1.5,
}


def _number(value: object) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    if not math.isfinite(value):
        return 0.0
    return max(0.0, float(value))


def engagement_total(item: NewsItem) -> float:
    """Weighted engagement count for ``item`` (0 when the source reports none)."""
    return sum(weight * _number(item.extra.get(key)) for key, weight in _ENGAGEMENT_WEIGHTS.items())


def _keyword_pattern(keyword: str) -> "re.Pattern[str]":
    escaped = re.escape(keyword)
    # match whole words/phrases so "ai" does not match "said" or "email"
    prefix = r"(?<!\w)" if keyword[:1].isalnum() or keyword[:1] == "_" else ""
    suffix = r"(?!\w)" if keyword[-1:].isalnum() or keyword[-1:] == "_" else ""
    return re.compile(prefix + escaped + suffix, re.IGNORECASE)


def _short_summary(item: NewsItem) -> str:
    text = " ".join((item.summary or item.title).split())
    if len(text) <= MAX_SUMMARY_CHARS:
        return text
    return text[: MAX_SUMMARY_CHARS - 1].rstrip() + "…"


class HeuristicScorer(Scorer):
    """Scores items from keyword matches and engagement, without an LLM."""

    def __init__(self, keywords: Sequence[str] = ()) -> None:
        seen = set()
        cleaned: List[Tuple[str, "re.Pattern[str]"]] = []
        for raw in keywords:
            keyword = " ".join(str(raw).split())
            if keyword and keyword.lower() not in seen:
                seen.add(keyword.lower())
                cleaned.append((keyword, _keyword_pattern(keyword)))
        self.keywords = [k for k, _ in cleaned]
        self._patterns = cleaned

    def matched_keywords(self, item: NewsItem) -> List[str]:
        text = f"{item.title}\n{item.summary or ''}"
        return [keyword for keyword, pattern in self._patterns if pattern.search(text)]

    def score_item(self, item: NewsItem) -> ScoredItem:
        matched = self.matched_keywords(item)
        keyword_bonus = min(MAX_KEYWORD_BONUS, KEYWORD_BONUS * len(matched))
        engagement = engagement_total(item)
        engagement_bonus = MAX_ENGAGEMENT_BONUS * min(
            1.0, math.log10(1.0 + engagement) / math.log10(1.0 + ENGAGEMENT_SATURATION)
        )
        score = clamp_score(BASE_SCORE + keyword_bonus + engagement_bonus)

        reasons = []
        if matched:
            reasons.append("matched " + ", ".join(matched))
        elif self.keywords:
            reasons.append("no keyword match")
        reasons.append(f"engagement {engagement:g}" if engagement else "no engagement data")
        return ScoredItem(
            item=item,
            score=round(score, 4),
            reason="heuristic: " + "; ".join(reasons),
            summary=_short_summary(item),
        )

    def score(self, items: Sequence[NewsItem]) -> List[ScoredItem]:
        return [self.score_item(item) for item in items]

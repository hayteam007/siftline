"""Offline evaluation of a scorer against a labelled set of news items.

An evaluation set is a JSON list of objects, each describing one
:class:`~siftline.models.NewsItem` plus a boolean ``important`` label::

    [{"title": "...", "url": "...", "source": "hn", "summary": "...",
      "extra": {"score": 900, "comments": 300}, "important": true}, ...]

:func:`evaluate` runs a scorer over the items and reports how well the
importance threshold separates the labelled important items from the rest
(precision, recall, F1, accuracy) and how well the raw scores rank them
(ROC AUC, i.e. the chance that a random important item outscores a random
unimportant one). It works with any ``Scorer``, so prompt or heuristic
changes can be compared on the same fixtures, offline with a fake LLM or
against a real endpoint.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, List, Sequence, Tuple, Union

from ..models import NewsItem
from .base import Scorer


@dataclass(frozen=True)
class LabelledItem:
    item: NewsItem
    important: bool


@dataclass
class EvalReport:
    threshold: float
    total: int
    true_positives: int
    false_positives: int
    true_negatives: int
    false_negatives: int
    auc: float
    #: titles the scorer got wrong, with their scores, for quick inspection
    misses: List[Tuple[str, float, bool]] = field(default_factory=list)

    @property
    def precision(self) -> float:
        flagged = self.true_positives + self.false_positives
        return self.true_positives / flagged if flagged else 0.0

    @property
    def recall(self) -> float:
        relevant = self.true_positives + self.false_negatives
        return self.true_positives / relevant if relevant else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0

    @property
    def accuracy(self) -> float:
        return (self.true_positives + self.true_negatives) / self.total if self.total else 0.0

    def format(self) -> str:
        lines = [
            f"items: {self.total}  threshold: {self.threshold:g}",
            f"precision: {self.precision:.2f}  recall: {self.recall:.2f}  "
            f"f1: {self.f1:.2f}  accuracy: {self.accuracy:.2f}  auc: {self.auc:.2f}",
            f"tp={self.true_positives} fp={self.false_positives} "
            f"tn={self.true_negatives} fn={self.false_negatives}",
        ]
        for title, score, important in self.misses:
            kind = "missed" if important else "false alarm"
            lines.append(f"  {kind}: {score:.2f}  {title}")
        return "\n".join(lines)


def _labelled_from_dict(index: int, data: Any) -> LabelledItem:
    if not isinstance(data, dict):
        raise ValueError(f"eval item {index} must be an object")
    title = data.get("title")
    important = data.get("important")
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"eval item {index} needs a non-empty 'title'")
    if not isinstance(important, bool):
        raise ValueError(f"eval item {index} needs a boolean 'important' label")
    extra = data.get("extra") or {}
    if not isinstance(extra, dict):
        raise ValueError(f"eval item {index} has a non-object 'extra'")
    item = NewsItem(
        source=str(data.get("source") or "eval"),
        title=title,
        url=str(data.get("url") or ""),
        summary=str(data.get("summary") or ""),
        extra=dict(extra),
    )
    return LabelledItem(item=item, important=important)


def parse_eval_set(data: Any) -> List[LabelledItem]:
    """Validate decoded JSON and turn it into labelled items."""
    if not isinstance(data, list) or not data:
        raise ValueError("eval set must be a non-empty JSON list")
    return [_labelled_from_dict(i, entry) for i, entry in enumerate(data)]


def load_eval_set(path: Union[str, Path]) -> List[LabelledItem]:
    """Load and validate an evaluation set from a JSON file."""
    with open(path, encoding="utf-8") as fh:
        return parse_eval_set(json.load(fh))


def roc_auc(scores: Sequence[float], labels: Sequence[bool]) -> float:
    """Probability that a random positive outscores a random negative (ties count half).

    Returns 0.5 when either class is empty, since ranking is then undefined.
    """
    positives = [s for s, l in zip(scores, labels) if l]
    negatives = [s for s, l in zip(scores, labels) if not l]
    if not positives or not negatives:
        return 0.5
    wins = 0.0
    for p in positives:
        for n in negatives:
            wins += 1.0 if p > n else 0.5 if p == n else 0.0
    return wins / (len(positives) * len(negatives))


def evaluate(scorer: Scorer, labelled: Sequence[LabelledItem], threshold: float = 0.7) -> EvalReport:
    """Score ``labelled`` with ``scorer`` and compare against the labels."""
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be between 0 and 1")
    items = [entry.item for entry in labelled]
    scored = scorer.score(items)
    if len(scored) != len(items):
        raise ValueError(f"scorer returned {len(scored)} results for {len(items)} items")
    tp = fp = tn = fn = 0
    misses: List[Tuple[str, float, bool]] = []
    for entry, result in zip(labelled, scored):
        if result.item != entry.item:
            raise ValueError("scorer returned results out of order")
        flagged = result.score >= threshold
        if flagged and entry.important:
            tp += 1
        elif flagged:
            fp += 1
            misses.append((entry.item.title, result.score, False))
        elif entry.important:
            fn += 1
            misses.append((entry.item.title, result.score, True))
        else:
            tn += 1
    return EvalReport(
        threshold=threshold,
        total=len(items),
        true_positives=tp,
        false_positives=fp,
        true_negatives=tn,
        false_negatives=fn,
        auc=roc_auc([s.score for s in scored], [e.important for e in labelled]),
        misses=misses,
    )

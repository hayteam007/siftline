"""One polling cycle: collect -> dedupe -> score -> publish -> mark seen."""
from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Dict, List, Sequence

from .collectors import Collector
from .models import NewsItem
from .publish import Publisher
from .scoring import Scorer
from .store import SeenStore

log = logging.getLogger(__name__)

#: errors a single source may raise without taking down the whole cycle
#: (``URLError``, timeouts and connection resets are all ``OSError``;
#: ``json.JSONDecodeError`` and collectors' malformed-payload errors are
#: ``ValueError``)
SOURCE_ERRORS = (ET.ParseError, OSError, UnicodeError, ValueError)


def _describe(collector: Collector) -> str:
    target = getattr(collector, "feed_url", None)
    return f"{collector.name}:{target}" if target else collector.name


@dataclass
class RunStats:
    collected: int = 0
    new: int = 0
    published: int = 0
    skipped: int = 0
    failed_sources: List[str] = field(default_factory=list)
    failed_publishes: int = 0

    def as_fields(self) -> Dict[str, int]:
        """Flat numeric fields for structured log records."""
        return {
            "collected": self.collected,
            "new": self.new,
            "published": self.published,
            "skipped": self.skipped,
            "failed_sources": len(self.failed_sources),
            "failed_publishes": self.failed_publishes,
        }


class Pipeline:
    def __init__(
        self,
        collectors: Sequence[Collector],
        store: SeenStore,
        scorer: Scorer,
        publisher: Publisher,
        threshold: float = 0.7,
    ) -> None:
        self.collectors = list(collectors)
        self.store = store
        self.scorer = scorer
        self.publisher = publisher
        self.threshold = threshold

    def collect(self, stats: RunStats) -> List[NewsItem]:
        items: List[NewsItem] = []
        for collector in self.collectors:
            name = _describe(collector)
            try:
                got = collector.collect()
            except SOURCE_ERRORS as exc:
                log.warning("collector %s failed: %s", name, exc,
                            extra={"source": name, "error": type(exc).__name__})
                stats.failed_sources.append(name)
                continue
            log.debug("collector %s returned %d items", name, len(got),
                      extra={"source": name, "items": len(got)})
            items.extend(got)
        stats.collected = len(items)
        return items

    def run_once(self) -> RunStats:
        stats = RunStats()
        new = self.store.filter_new(self.collect(stats))
        stats.new = len(new)
        if not new:
            return stats

        done: List[str] = []
        for scored in self.scorer.score(new):
            fp = scored.item.fingerprint
            if scored.score < self.threshold:
                stats.skipped += 1
                done.append(fp)
                continue
            try:
                self.publisher.publish(scored)
            except Exception:  # publisher failures are retried next cycle
                log.exception("publishing %s failed", scored.item.url,
                              extra={"url": scored.item.url})
                stats.failed_publishes += 1
                continue
            stats.published += 1
            done.append(fp)

        # mark only fully handled items so failed publishes are retried
        self.store.add_many(done)
        return stats

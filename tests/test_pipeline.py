import xml.etree.ElementTree as ET
from typing import List, Sequence
from urllib.error import URLError

from siftline.collectors import Collector, RssCollector
from siftline.models import NewsItem
from siftline.pipeline import Pipeline
from siftline.publish import MemoryPublisher
from siftline.scoring import PassThroughScorer, ScoredItem, Scorer
from siftline.store import MemorySeenStore


def _item(n):
    return NewsItem(source="test", title=f"Story {n}", url=f"https://e.com/{n}")


class StaticCollector(Collector):
    name = "static"

    def __init__(self, items):
        self.items = items

    def collect(self):
        return list(self.items)


class FailingCollector(Collector):
    name = "failing"

    def __init__(self, exc):
        self.exc = exc

    def collect(self):
        raise self.exc


class TitleScorer(Scorer):
    """Scores 1.0 for even story numbers, 0.0 otherwise."""

    def score(self, items: Sequence[NewsItem]) -> List[ScoredItem]:
        return [ScoredItem(i, 1.0 if int(i.title.split()[-1]) % 2 == 0 else 0.0) for i in items]


class FlakyPublisher(MemoryPublisher):
    def __init__(self, fail_urls):
        super().__init__()
        self.fail_urls = set(fail_urls)

    def publish(self, scored):
        if scored.item.url in self.fail_urls:
            raise RuntimeError("telegram down")
        super().publish(scored)


def _pipeline(collectors, scorer=None, publisher=None, store=None):
    return Pipeline(
        collectors,
        MemorySeenStore() if store is None else store,
        scorer or PassThroughScorer(),
        publisher or MemoryPublisher(),
        threshold=0.5,
    )


def test_publishes_new_items_once():
    pub = MemoryPublisher()
    p = _pipeline([StaticCollector([_item(1), _item(2)])], publisher=pub)
    stats = p.run_once()
    assert (stats.collected, stats.new, stats.published) == (2, 2, 2)
    stats = p.run_once()
    assert (stats.new, stats.published) == (0, 0)
    assert [s.item.url for s in pub.published] == ["https://e.com/1", "https://e.com/2"]


def test_dedupes_across_collectors():
    p = _pipeline([StaticCollector([_item(1)]), StaticCollector([_item(1), _item(2)])])
    assert p.run_once().new == 2


def test_failing_collector_is_isolated():
    bad = FailingCollector(URLError("no route"))
    broken_feed = RssCollector("https://bad.example/feed", fetch=lambda url: "<rss><oops")
    p = _pipeline([bad, broken_feed, StaticCollector([_item(1)])])
    stats = p.run_once()
    assert stats.published == 1
    assert stats.failed_sources == ["failing", "rss:https://bad.example/feed"]


def test_parse_error_is_a_source_error():
    p = _pipeline([FailingCollector(ET.ParseError("bad xml"))])
    assert p.run_once().failed_sources == ["failing"]


def test_below_threshold_items_are_marked_seen_but_not_published():
    store = MemorySeenStore()
    pub = MemoryPublisher()
    p = _pipeline([StaticCollector([_item(1), _item(2)])], scorer=TitleScorer(), publisher=pub, store=store)
    stats = p.run_once()
    assert (stats.published, stats.skipped) == (1, 1)
    assert [s.item.url for s in pub.published] == ["https://e.com/2"]
    assert store.has(_item(1).fingerprint)


def test_failed_publish_is_retried_next_cycle():
    store = MemorySeenStore()
    pub = FlakyPublisher(fail_urls={"https://e.com/1"})
    p = _pipeline([StaticCollector([_item(1), _item(2)])], publisher=pub, store=store)
    stats = p.run_once()
    assert (stats.published, stats.failed_publishes) == (1, 1)
    assert not store.has(_item(1).fingerprint)
    pub.fail_urls.clear()
    stats = p.run_once()
    assert (stats.new, stats.published) == (1, 1)


def test_malformed_payload_value_error_is_isolated():
    # JSON decode errors and collectors' "unexpected payload" errors are ValueError
    bad = FailingCollector(ValueError("unexpected Reddit listing payload"))
    good = StaticCollector([_item(1)])
    publisher = MemoryPublisher()
    pipe = Pipeline([bad, good], MemorySeenStore(), PassThroughScorer(), publisher)
    stats = pipe.run_once()
    assert stats.failed_sources == ["failing"]
    assert stats.published == 1

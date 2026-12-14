import io

import pytest

from siftline.models import NewsItem
from siftline.publish import MemoryPublisher, Publisher, StdoutPublisher
from siftline.scoring import PassThroughScorer, ScoredItem, Scorer


def _item(n):
    return NewsItem(source="rss:test", title=f"Story {n}", url=f"https://e.com/{n}", summary="s")


def test_passthrough_scores_every_item_in_order():
    scorer = PassThroughScorer(score=0.5)
    assert isinstance(scorer, Scorer)
    items = [_item(1), _item(2)]
    scored = scorer.score(items)
    assert [s.item for s in scored] == items
    assert all(s.score == 0.5 and s.summary == "s" for s in scored)


def test_scored_item_rejects_out_of_range_score():
    with pytest.raises(ValueError):
        ScoredItem(item=_item(1), score=1.5)


def test_memory_publisher_records_items():
    pub = MemoryPublisher()
    assert isinstance(pub, Publisher)
    s = ScoredItem(item=_item(1), score=0.9)
    pub.publish(s)
    assert pub.published == [s]


def test_stdout_publisher_writes_one_line():
    buf = io.StringIO()
    StdoutPublisher(stream=buf).publish(ScoredItem(item=_item(7), score=0.8))
    assert buf.getvalue() == "[0.80] Story 7 — https://e.com/7 (rss:test)\n"

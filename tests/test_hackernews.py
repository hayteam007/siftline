import pytest

from siftline.collectors import Collector, HackerNewsCollector
from siftline.collectors.hackernews import item_to_news

BASE = "https://hn.test/v0"

ITEMS = {
    1: {"id": 1, "type": "story", "title": "Big launch", "url": "https://ex.com/a",
        "score": 250, "descendants": 40, "by": "pg", "time": 1765188000},
    2: {"id": 2, "type": "story", "title": "Ask HN: anything?", "score": 5, "time": 1765188000},
    3: {"id": 3, "type": "job", "title": "We're hiring", "url": "https://ex.com/job"},
    4: {"id": 4, "type": "story", "deleted": True},
    5: None,
}


def fake_fetch(calls=None, fail=()):
    def fetch(url):
        if calls is not None:
            calls.append(url)
        if url == f"{BASE}/topstories.json":
            return [1, 2, 3, 4, 5, 6, 7]
        story_id = int(url.rsplit("/", 1)[1].split(".")[0])
        if story_id in fail:
            raise OSError("boom")
        return ITEMS.get(story_id)
    return fetch


def test_collects_usable_stories_only():
    c = HackerNewsCollector(fetch_json=fake_fetch(), api_base=BASE)
    assert isinstance(c, Collector)
    items = c.collect()
    assert [i.title for i in items] == ["Big launch", "Ask HN: anything?"]
    first = items[0]
    assert first.source == "hackernews"
    assert first.url == "https://ex.com/a"
    assert first.extra["score"] == 250 and first.extra["comments"] == 40
    assert first.published_at.tzinfo is not None


def test_text_post_links_to_discussion():
    item = item_to_news(ITEMS[2])
    assert item.url == "https://news.ycombinator.com/item?id=2"
    assert item.extra["discussion_url"] == item.url


def test_limit_caps_item_requests():
    calls = []
    HackerNewsCollector(limit=2, fetch_json=fake_fetch(calls), api_base=BASE).collect()
    assert calls == [f"{BASE}/topstories.json", f"{BASE}/item/1.json", f"{BASE}/item/2.json"]


def test_one_failing_item_does_not_sink_source():
    items = HackerNewsCollector(fetch_json=fake_fetch(fail={1}), api_base=BASE).collect()
    assert [i.title for i in items] == ["Ask HN: anything?"]


def test_min_score_filters_low_stories():
    items = HackerNewsCollector(min_score=100, fetch_json=fake_fetch(), api_base=BASE).collect()
    assert [i.title for i in items] == ["Big launch"]


def test_id_list_failure_raises_for_pipeline_isolation():
    def broken(url):
        raise OSError("down")
    with pytest.raises(OSError):
        HackerNewsCollector(fetch_json=broken, api_base=BASE).collect()


def test_rejects_bad_arguments():
    with pytest.raises(ValueError):
        HackerNewsCollector(feed="worst")
    with pytest.raises(ValueError):
        HackerNewsCollector(limit=0)

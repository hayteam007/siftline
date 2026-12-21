import pytest

from siftline.collectors import Collector, RedditCollector
from siftline.collectors.reddit import normalize_subreddit, post_to_news

BASE = "https://reddit.test"


def _listing(*posts):
    return {"kind": "Listing", "data": {"children": [{"kind": "t3", "data": p} for p in posts]}}


LINK_POST = {
    "id": "abc1",
    "subreddit": "MachineLearning",
    "title": "[R] Fast attention kernel",
    "url_overridden_by_dest": "https://arxiv.org/abs/2601.00001",
    "permalink": "/r/MachineLearning/comments/abc1/fast_attention_kernel/",
    "is_self": False,
    "score": 420,
    "num_comments": 55,
    "author": "researcher",
    "created_utc": 1765900000,
    "stickied": False,
    "link_flair_text": "Research",
}

SELF_POST = {
    "id": "abc2",
    "subreddit": "MachineLearning",
    "title": "[D] Benchmarks for small models",
    "url": "https://www.reddit.com/r/MachineLearning/comments/abc2/benchmarks/",
    "permalink": "/r/MachineLearning/comments/abc2/benchmarks/",
    "is_self": True,
    "selftext": "Line one.\n\n  Line two with   extra spaces.",
    "score": 85,
    "num_comments": 19,
    "author": "curious",
    "created_utc": 1765903600,
    "stickied": False,
}

STICKIED_POST = {
    "id": "mod1",
    "subreddit": "MachineLearning",
    "title": "Weekly Simple Questions Thread",
    "permalink": "/r/MachineLearning/comments/mod1/weekly/",
    "is_self": True,
    "score": 10,
    "stickied": True,
}

REMOVED_POST = {
    "id": "rem1",
    "subreddit": "MachineLearning",
    "title": "Removed post",
    "permalink": "/r/MachineLearning/comments/rem1/removed/",
    "is_self": True,
    "removed_by_category": "moderator",
    "score": 500,
}


def test_collects_link_and_self_posts_and_skips_stickied_and_removed():
    calls = []

    def fetch(url):
        calls.append(url)
        return _listing(LINK_POST, SELF_POST, STICKIED_POST, REMOVED_POST)

    c = RedditCollector("r/MachineLearning", sort="hot", limit=10, fetch_json=fetch, api_base=BASE)
    assert isinstance(c, Collector)
    assert c.name == "reddit:r/MachineLearning"
    items = c.collect()

    assert calls == [f"{BASE}/r/MachineLearning/hot.json?limit=10&raw_json=1"]
    assert [i.title for i in items] == ["[R] Fast attention kernel", "[D] Benchmarks for small models"]

    link, self_post = items
    assert link.source == "reddit:r/MachineLearning"
    assert link.url == "https://arxiv.org/abs/2601.00001"
    assert link.summary == ""
    assert link.published_at.tzinfo is not None
    assert link.extra["score"] == 420 and link.extra["comments"] == 55
    assert link.extra["discussion_url"] == f"{BASE}/r/MachineLearning/comments/abc1/fast_attention_kernel/"
    assert link.extra["flair"] == "Research"

    assert self_post.url == f"{BASE}/r/MachineLearning/comments/abc2/benchmarks/"
    assert self_post.summary == "Line one. Line two with extra spaces."
    assert self_post.extra["is_self"] is True


def test_include_stickied_and_min_score():
    payload = _listing(LINK_POST, SELF_POST, STICKIED_POST)
    items = RedditCollector("MachineLearning", min_score=100, fetch_json=lambda u: payload, api_base=BASE).collect()
    assert [i.title for i in items] == ["[R] Fast attention kernel"]

    with_stickied = RedditCollector(
        "MachineLearning", include_stickied=True, fetch_json=lambda u: payload, api_base=BASE
    ).collect()
    assert len(with_stickied) == 3


def test_self_post_summary_truncates_long_selftext():
    long_post = {**SELF_POST, "selftext": "word " * 200}
    item = post_to_news(long_post, base_url=BASE)
    assert item is not None
    assert len(item.summary) <= 500
    assert item.summary.endswith("…")


def test_relative_link_resolved_against_base():
    crosspost = {**LINK_POST, "url_overridden_by_dest": "/r/LocalLLaMA/comments/xyz/cross/"}
    item = post_to_news(crosspost, base_url=BASE)
    assert item is not None
    assert item.url == f"{BASE}/r/LocalLLaMA/comments/xyz/cross/"


def test_malformed_payload_raises_for_pipeline_isolation():
    with pytest.raises(ValueError):
        RedditCollector("MachineLearning", fetch_json=lambda u: {"oops": True}, api_base=BASE).collect()


def test_normalize_and_validate_arguments():
    assert normalize_subreddit(" /r/LocalLLaMA/ ") == "LocalLLaMA"
    assert normalize_subreddit("python") == "python"
    with pytest.raises(ValueError):
        normalize_subreddit("bad/name")
    with pytest.raises(ValueError):
        RedditCollector("python", sort="controversial")
    with pytest.raises(ValueError):
        RedditCollector("python", limit=0)
    with pytest.raises(ValueError):
        RedditCollector("python", limit=101)

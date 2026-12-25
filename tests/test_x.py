import math
from datetime import timezone
import urllib.parse
import pytest

from siftline.collectors.x import (
    XCollector,
    normalize_username,
    tweet_to_news,
    username_query,
)


def _sample_payload():
    return {
        "data": [
            {
                "id": "1900000000000000001",
                "author_id": "u1",
                "text": "Launching siftline v0.2 today!\nFull support for X API v2 recent search.",
                "created_at": "2026-12-23T14:30:00.000Z",
                "public_metrics": {
                    "like_count": 42,
                    "retweet_count": 7,
                    "reply_count": 3,
                },
            },
            {
                "id": "1900000000000000002",
                "author_id": "u_missing",
                "text": "Short low-engagement post",
                "created_at": "2026-12-23T15:00:00Z",
                "public_metrics": {
                    "like_count": 2,
                    "retweet_count": 0,
                    "reply_count": 1,
                },
            },
        ],
        "includes": {
            "users": [
                {"id": "u1", "username": "karpathy", "name": "Andrej Karpathy"},
            ]
        },
        "meta": {"result_count": 2},
    }


def test_normalize_username_and_query():
    assert normalize_username(" @karpathy ") == "karpathy"
    assert normalize_username("OpenAI") == "OpenAI"
    assert username_query("@karpathy") == "from:karpathy -is:retweet"
    assert username_query("karpathy", include_retweets=True) == "from:karpathy"
    for bad in ("", "@", "bad handle", "too_long_username_1234", "a/b"):
        with pytest.raises(ValueError):
            normalize_username(bad)


def test_collect_parses_tweets_expands_users_and_builds_urls():
    seen_urls = []

    def fake_fetch(url):
        seen_urls.append(url)
        return _sample_payload()

    col = XCollector(query="siftline OR llm", limit=20, fetch_json=fake_fetch)
    items = col.collect()

    assert len(seen_urls) == 1
    parsed = urllib.parse.urlparse(seen_urls[0])
    qs = urllib.parse.parse_qs(parsed.query)
    assert parsed.path.endswith("/tweets/search/recent")
    assert qs["query"] == ["siftline OR llm"]
    assert qs["max_results"] == ["20"]
    assert qs["expansions"] == ["author_id"]

    assert len(items) == 2
    first, second = items
    assert first.source == "x:@karpathy"
    assert first.url == "https://x.com/karpathy/status/1900000000000000001"
    assert first.title == "Launching siftline v0.2 today!"
    assert first.summary == "Launching siftline v0.2 today! Full support for X API v2 recent search."
    assert first.published_at.tzinfo == timezone.utc
    assert first.published_at.year == 2026
    assert first.extra["username"] == "karpathy"
    assert first.extra["author_name"] == "Andrej Karpathy"
    assert (first.extra["likes"], first.extra["retweets"], first.extra["replies"]) == (42, 7, 3)

    # Missing user expansion falls back to /i/web/status/<id> and avoids duplicate summary
    assert second.source == "x"
    assert second.url == "https://x.com/i/web/status/1900000000000000002"
    assert second.title == "Short low-engagement post"
    assert second.summary == ""


def test_collect_filters_by_min_likes():
    col = XCollector(query="ai", min_likes=10, fetch_json=lambda _u: _sample_payload())
    items = col.collect()
    assert len(items) == 1
    assert items[0].extra["tweet_id"] == "1900000000000000001"


def test_collect_handles_empty_search_results():
    col = XCollector(query="rare_query", fetch_json=lambda _u: {"meta": {"result_count": 0}})
    assert col.collect() == []


def test_malformed_payload_raises_value_error():
    for bad in ("not a dict", {}, {"errors": [{"message": "bad query"}]}, {"data": "not a list"}):
        col = XCollector(query="ai", fetch_json=lambda _u, b=bad: b)
        with pytest.raises(ValueError):
            col.collect()


def test_long_single_line_tweet_truncates_title_and_keeps_summary():
    long_text = "word " * 40
    item = tweet_to_news({"id": "42", "text": long_text, "public_metrics": {"like_count": None}})
    assert item is not None
    assert len(item.title) <= 120 and item.title.endswith("…")
    assert item.summary.startswith("word word")
    assert item.extra["likes"] == 0


def test_constructor_validation():
    with pytest.raises(ValueError):
        XCollector(query="  ", bearer_token="tok")
    with pytest.raises(ValueError):
        XCollector(query="ai", bearer_token="")  # no token and no fetch_json
    with pytest.raises(ValueError):
        XCollector(query="ai", bearer_token="tok", limit=5)
    with pytest.raises(ValueError):
        XCollector(query="ai", bearer_token="tok", limit=101)
    with pytest.raises(ValueError):
        XCollector(query="ai", bearer_token="tok", min_likes=-1)


def test_non_finite_metrics_do_not_fail_the_batch():
    payload = {
        "data": [
            {"id": "1", "text": "good post", "public_metrics": {"like_count": 5}},
            {
                "id": "2",
                "text": "odd metrics",
                "public_metrics": {
                    "like_count": math.inf,
                    "retweet_count": math.nan,
                    "reply_count": -math.inf,
                },
            },
            {"id": "3", "text": "bool metric", "public_metrics": {"like_count": True}},
        ],
        "meta": {"result_count": 3},
    }
    items = XCollector(query="ai", fetch_json=lambda _u: payload).collect()
    assert [i.extra["tweet_id"] for i in items] == ["1", "2", "3"]
    odd = items[1].extra
    assert (odd["likes"], odd["retweets"], odd["replies"]) == (0, 0, 0)
    assert items[2].extra["likes"] == 0


def test_negative_metric_is_clamped_to_zero():
    item = tweet_to_news({"id": "9", "text": "neg", "public_metrics": {"like_count": -3}})
    assert item is not None and item.extra["likes"] == 0

import json
import math
from datetime import datetime, timezone

import pytest

from siftline.models import NewsItem
from siftline.scoring import (
    SYSTEM_PROMPT,
    ScoringResponseError,
    build_messages,
    build_user_prompt,
    clamp_score,
    parse_scoring_response,
)


def _item(n, **kw):
    kw.setdefault("summary", f"Summary {n}")
    return NewsItem(source=kw.pop("source", "rss:test"), title=kw.pop("title", f"Story {n}"),
                    url=f"https://e.com/{n}", **kw)


def test_clamp_score_bounds_and_nan():
    assert clamp_score(0.4) == 0.4
    assert clamp_score(-0.2) == 0.0
    assert clamp_score(1.7) == 1.0
    assert clamp_score(math.inf) == 1.0
    assert clamp_score(-math.inf) == 0.0
    assert clamp_score(math.nan) == 0.0


def test_build_messages_has_system_rubric_and_json_batch():
    items = [
        _item(1, extra={"score": 120, "comments": 30, "by": "alice"}),
        _item(2, source="x:@karpathy", summary="", published_at=datetime(2026, 12, 25, 9, 0, tzinfo=timezone.utc),
              extra={"likes": 42, "retweets": 7}),
    ]
    messages = build_messages(items, topics=["LLM", " ", "open source"])
    assert [m["role"] for m in messages] == ["system", "user"]
    assert messages[0]["content"] == SYSTEM_PROMPT
    assert '"results"' in SYSTEM_PROMPT and "0.0 to 1.0" in SYSTEM_PROMPT

    user = messages[1]["content"]
    assert "LLM, open source" in user
    batch = json.loads(user[user.index("["):])
    assert [b["id"] for b in batch] == [0, 1]
    assert batch[0]["engagement"] == {"score": 120, "comments": 30}
    assert batch[0]["summary"] == "Summary 1"
    assert "summary" not in batch[1]
    assert batch[1]["published_at"].startswith("2026-12-25T09:00")
    assert batch[1]["engagement"] == {"likes": 42, "retweets": 7}


def test_user_prompt_without_topics_and_skips_bad_engagement():
    item = _item(1, extra={"score": math.nan, "likes": True, "comments": "many"})
    prompt = build_user_prompt([item])
    assert "Topics the reader" not in prompt
    batch = json.loads(prompt[prompt.index("["):])
    assert "engagement" not in batch[0]


def test_parse_response_orders_by_id_and_clamps():
    items = [_item(1), _item(2), _item(3)]
    reply = json.dumps({"results": [
        {"id": 2, "score": 0.2, "reason": "minor", "summary": "Third."},
        {"id": "0", "score": 1.4, "reason": "big   news", "summary": "First."},
        {"id": 1, "score": "0.55", "reason": "", "summary": ""},
    ]})
    scored = parse_scoring_response(reply, items)
    assert [s.item for s in scored] == items
    assert [s.score for s in scored] == [1.0, 0.55, 0.2]
    assert scored[0].reason == "big news"
    assert scored[1].summary == "Summary 2"  # falls back to the item's own summary
    assert scored[2].summary == "Third."


def test_parse_response_accepts_code_fence_prose_and_bare_list():
    items = [_item(1)]
    fenced = '```json\n{"results": [{"id": 0, "score": 0.8, "reason": "r", "summary": "s"}]}\n```'
    assert parse_scoring_response(fenced, items)[0].score == 0.8
    prose = 'Here you go: {"results": [{"id": 0, "score": 0.3}]} Thanks!'
    assert parse_scoring_response(prose, items)[0].score == 0.3
    bare = '[{"id": 0, "score": 0.6}]'
    assert parse_scoring_response(bare, items)[0].score == 0.6


def test_parse_response_truncates_long_reason_and_summary():
    items = [_item(1)]
    reply = json.dumps({"results": [{"id": 0, "score": 0.5, "reason": "r" * 500, "summary": "s " * 400}]})
    scored = parse_scoring_response(reply, items)[0]
    assert len(scored.reason) <= 200 and scored.reason.endswith("…")
    assert len(scored.summary) <= 300 and scored.summary.endswith("…")


@pytest.mark.parametrize("reply", [
    "not json at all",
    '{"scores": []}',
    '{"results": [{"id": 0, "score": 0.5}]}',  # missing id 1
    '{"results": [{"id": 0, "score": 0.5}, {"id": 0, "score": 0.6}]}',  # duplicate
    '{"results": [{"id": 0, "score": 0.5}, {"id": 5, "score": 0.6}]}',  # out of range
    '{"results": [{"id": 0, "score": 0.5}, {"id": true, "score": 0.6}]}',
    '{"results": [{"id": 0, "score": "high"}, {"id": 1, "score": 0.6}]}',
    '{"results": [{"id": 0, "score": true}, {"id": 1, "score": 0.6}]}',
    '{"results": ["oops", {"id": 1, "score": 0.6}]}',
    '{"results": [{"id": 0, "score": NaN}, {"id": 1, "score": 0.6}]}',
    '{"results": [{"id": 0, "score": Infinity}, {"id": 1, "score": 0.6}]}',
    '{"results": [{"id": 0, "score": "inf"}, {"id": 1, "score": 0.6}]}',
    '{"results": [{"id": 0, "score": "-Infinity"}, {"id": 1, "score": 0.6}]}',
])
def test_parse_response_rejects_malformed_replies(reply):
    with pytest.raises(ScoringResponseError):
        parse_scoring_response(reply, [_item(1), _item(2)])


def test_parse_empty_batch():
    assert parse_scoring_response('{"results": []}', []) == []

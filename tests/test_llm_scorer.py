import http.client
import io
import json
import ssl
import urllib.error

import pytest

from siftline.models import NewsItem
from siftline.scoring import HeuristicScorer
from siftline.scoring.llm import (
    LLMError,
    LLMScorer,
    LLMScoringError,
    extract_message_content,
    _retry_after_seconds,
    urllib_transport,
)
from siftline.scoring import llm as llm_module
from siftline.scoring.prompt import ScoringResponseError


def _item(n):
    return NewsItem(source="rss:test", title=f"Story {n}", url=f"https://e.com/{n}", summary=f"Summary {n}")


def _completion(results):
    content = json.dumps({"results": results})
    return json.dumps({"choices": [{"message": {"role": "assistant", "content": content}}]})


class FakeLLM:
    """Transport that scores each item by its id, or replays scripted outcomes."""

    def __init__(self, script=None):
        self.script = list(script or [])
        self.calls = []

    def __call__(self, url, headers, body, timeout):
        payload = json.loads(body)
        self.calls.append({"url": url, "headers": dict(headers), "payload": payload, "timeout": timeout})
        if self.script:
            outcome = self.script.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            if outcome is not None:
                return outcome
        user = payload["messages"][1]["content"]
        ids = json.loads(user[user.index("["):])
        return _completion([{"id": d["id"], "score": 0.1 * (d["id"] + 1), "reason": "r", "summary": "s"}
                            for d in ids])


def _scorer(transport, **kw):
    kw.setdefault("sleep", lambda s: None)
    return LLMScorer("sk-test", "test-model", transport=transport, **kw)


def test_scores_batch_and_sends_openai_compatible_request():
    fake = FakeLLM()
    scorer = _scorer(fake, base_url="https://llm.example/v1/", topics=["AI"], timeout=5)
    items = [_item(1), _item(2)]
    out = scorer.score(items)
    assert [s.item for s in out] == items
    assert [s.score for s in out] == pytest.approx([0.1, 0.2])
    call = fake.calls[0]
    assert call["url"] == "https://llm.example/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-test"
    assert call["payload"]["model"] == "test-model"
    assert call["payload"]["temperature"] == 0
    assert call["payload"]["messages"][0]["role"] == "system"
    assert "AI" in call["payload"]["messages"][1]["content"]
    assert call["timeout"] == 5


def test_splits_items_into_batches_preserving_order():
    fake = FakeLLM()
    items = [_item(n) for n in range(5)]
    out = _scorer(fake, batch_size=2).score(items)
    assert len(fake.calls) == 3
    assert [s.item for s in out] == items


def test_empty_input_makes_no_request():
    fake = FakeLLM()
    assert _scorer(fake).score([]) == []
    assert fake.calls == []


def test_retries_transient_errors_with_exponential_backoff():
    sleeps = []
    fake = FakeLLM([LLMError("boom", status=503), LLMError("timeout"), None])
    out = _scorer(fake, backoff=2.0, sleep=sleeps.append).score([_item(1)])
    assert len(out) == 1 and len(fake.calls) == 3
    assert sleeps == [2.0, 4.0]


def test_honours_retry_after_capped():
    sleeps = []
    fake = FakeLLM([LLMError("slow down", status=429, retry_after=7), LLMError("again", retry_after=999), None])
    _scorer(fake, sleep=sleeps.append).score([_item(1)])
    assert sleeps == [7, 60.0]


def test_retries_unparseable_reply():
    fake = FakeLLM(["not json", json.dumps({"choices": [{"message": {"content": "nope"}}]}), None])
    out = _scorer(fake).score([_item(1)])
    assert len(fake.calls) == 3 and out[0].score == pytest.approx(0.1)


def test_permanent_error_is_not_retried_and_falls_back():
    fake = FakeLLM([LLMError("unauthorized", status=401, retryable=False)])
    items = [_item(1)]
    out = _scorer(fake, fallback=HeuristicScorer()).score(items)
    assert len(fake.calls) == 1
    assert out == HeuristicScorer().score(items)


def test_falls_back_only_for_the_failing_batch():
    fake = FakeLLM([LLMError("down", status=500)] * 2 + [None])
    items = [_item(1), _item(2)]
    out = _scorer(fake, batch_size=1, max_retries=1, fallback=HeuristicScorer()).score(items)
    assert out[0] == HeuristicScorer().score([items[0]])[0]
    assert out[1].score == pytest.approx(0.1)


def test_raises_without_fallback():
    fake = FakeLLM([LLMError("down")] * 3)
    with pytest.raises(LLMScoringError):
        _scorer(fake, max_retries=2).score([_item(1)])
    assert len(fake.calls) == 3


def test_repr_hides_api_key():
    assert "sk-test" not in repr(_scorer(FakeLLM()))


@pytest.mark.parametrize("kw", [
    {"batch_size": 0}, {"batch_size": 51}, {"max_retries": -1}, {"timeout": 0}, {"backoff": -1},
])
def test_rejects_bad_settings(kw):
    with pytest.raises(ValueError):
        _scorer(FakeLLM(), **kw)


def test_requires_key_and_model():
    with pytest.raises(ValueError):
        LLMScorer("", "m")
    with pytest.raises(ValueError):
        LLMScorer("k", "")


@pytest.mark.parametrize("text", [
    "garbage", "{}", '{"choices": []}', '{"choices": [{"message": {"content": null}}]}',
])
def test_extract_message_content_rejects_bad_payloads(text):
    with pytest.raises(ScoringResponseError):
        extract_message_content(text)


@pytest.mark.parametrize("value,expected", [
    ("5", 5.0), (" 1.5 ", 1.5), (None, None), ("", None), ("-1", None), ("inf", None), ("soon", None),
])
def test_retry_after_seconds(value, expected):
    assert _retry_after_seconds(value) == expected


class _BrokenResponse:
    """Context-manager response whose read() raises the given error."""

    def __init__(self, error):
        self.error = error

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        raise self.error


@pytest.mark.parametrize(
    "error",
    [
        http.client.IncompleteRead(b"{\"choi", 120),
        ssl.SSLError("decryption failed"),
        ConnectionResetError("reset by peer"),
        TimeoutError("read timed out"),
    ],
)
def test_transport_maps_mid_body_failures_to_retryable_llm_error(monkeypatch, error):
    monkeypatch.setattr(llm_module.urllib.request, "urlopen", lambda req, timeout: _BrokenResponse(error))
    with pytest.raises(LLMError) as exc:
        urllib_transport("https://llm.example/v1/chat/completions", {}, b"{}", 5)
    assert exc.value.retryable
    assert exc.value.status is None


def test_transport_maps_http_errors_with_retry_after(monkeypatch):
    def fail(req, timeout):
        headers = http.client.HTTPMessage()
        headers["Retry-After"] = "7"
        raise urllib.error.HTTPError(req.full_url, 429, "Too Many Requests", headers, io.BytesIO(b""))

    monkeypatch.setattr(llm_module.urllib.request, "urlopen", fail)
    with pytest.raises(LLMError) as exc:
        urllib_transport("https://llm.example/v1/chat/completions", {}, b"{}", 5)
    assert exc.value.status == 429
    assert exc.value.retryable
    assert exc.value.retry_after == 7.0


def test_truncated_response_falls_back_instead_of_aborting(monkeypatch):
    monkeypatch.setattr(
        llm_module.urllib.request, "urlopen",
        lambda req, timeout: _BrokenResponse(http.client.IncompleteRead(b"", 10)),
    )
    fallback = HeuristicScorer()
    scorer = LLMScorer("sk-test", "test-model", max_retries=1, fallback=fallback, sleep=lambda s: None)
    items = [_item(1)]
    assert scorer.score(items) == fallback.score(items)

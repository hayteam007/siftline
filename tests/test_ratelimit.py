from email.message import Message
from urllib.error import HTTPError

import pytest

from siftline.collectors import Collector, RateLimitedCollector
from siftline.collectors.ratelimit import parse_retry_after
from siftline.models import NewsItem


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Scripted(Collector):
    name = "scripted"

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0

    def collect(self):
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else []
        if isinstance(outcome, Exception):
            raise outcome
        return outcome


def _item(n):
    return NewsItem(source="t", title=f"t{n}", url=f"https://e.com/{n}")


def _http(code, retry_after=None):
    headers = Message()
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return HTTPError("https://e.com", code, "err", headers, None)


def _wrap(inner, clock, **kw):
    return RateLimitedCollector(inner, clock=clock, wall_clock=clock, **kw)


def test_min_interval_skips_until_elapsed():
    clock = Clock()
    inner = Scripted([[_item(1)], [_item(2)]])
    c = _wrap(inner, clock, min_interval=300)
    assert [i.title for i in c.collect()] == ["t1"]
    clock.now += 100
    assert c.collect() == []
    assert inner.calls == 1
    assert c.skipped_calls == 1
    clock.now += 200
    assert [i.title for i in c.collect()] == ["t2"]
    assert inner.calls == 2


def test_zero_min_interval_fetches_every_time():
    clock = Clock()
    inner = Scripted([[_item(1)], [_item(1)]])
    c = _wrap(inner, clock)
    c.collect()
    c.collect()
    assert inner.calls == 2


def test_failures_back_off_exponentially_and_reset_on_success():
    clock = Clock()
    err = OSError("down")
    inner = Scripted([err, err, [_item(1)]])
    c = _wrap(inner, clock, backoff_base=60)
    with pytest.raises(OSError):
        c.collect()
    clock.now += 59
    assert c.collect() == []  # still backing off after first failure (60s)
    clock.now += 1
    with pytest.raises(OSError):
        c.collect()
    clock.now += 119
    assert c.collect() == []  # second consecutive failure waits 120s
    clock.now += 1
    assert len(c.collect()) == 1
    assert c.consecutive_failures == 0


def test_backoff_is_capped():
    clock = Clock()
    inner = Scripted([OSError("x")] * 5)
    c = _wrap(inner, clock, backoff_base=100, max_backoff=250)
    waits = []
    for _ in range(4):
        with pytest.raises(OSError):
            c.collect()
        waits.append(c.waiting())
        clock.now += c.waiting()
    assert waits == [100, 200, 250, 250]


def test_retry_after_seconds_is_honored_on_429():
    clock = Clock()
    inner = Scripted([_http(429, "600"), [_item(1)]])
    c = _wrap(inner, clock, backoff_base=60)
    with pytest.raises(HTTPError):
        c.collect()
    assert c.waiting() == 600
    clock.now += 599
    assert c.collect() == []
    clock.now += 1
    assert len(c.collect()) == 1


def test_retry_after_http_date():
    # 1970-01-01 00:20:00 GMT is epoch 1200; wall clock at 1000 -> 200s
    assert parse_retry_after("Thu, 01 Jan 1970 00:20:00 GMT", 1000.0) == 200
    assert parse_retry_after("30", 0) == 30
    assert parse_retry_after("garbage", 0) is None
    assert parse_retry_after(None, 0) is None


def test_backoff_disabled_retries_next_cycle():
    clock = Clock()
    inner = Scripted([OSError("x"), [_item(1)]])
    c = _wrap(inner, clock, backoff_base=0)
    with pytest.raises(OSError):
        c.collect()
    assert len(c.collect()) == 1


def test_wrapper_keeps_name_and_feed_url_and_validates():
    inner = Scripted([])
    inner.feed_url = "https://e.com/feed"
    c = RateLimitedCollector(inner)
    assert c.name == "scripted" and c.feed_url == "https://e.com/feed"
    with pytest.raises(ValueError):
        RateLimitedCollector(inner, min_interval=-1)

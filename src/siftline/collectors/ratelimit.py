"""Per-source rate limiting and backoff around any collector.

A wrapped collector is not fetched more often than ``min_interval`` seconds.
After a failure the source backs off: an HTTP 429/503 ``Retry-After`` header
is honored when present, otherwise the wait grows exponentially with
consecutive failures (``backoff_base * 2**(failures-1)``), capped at
``max_backoff``. While a source is waiting, ``collect()`` returns no items
instead of hitting the network again, so one throttled platform does not
keep getting 429s on every poll cycle. The wrapper remembers the failure
state across cycles, so it must live as long as the poll loop does.
"""
from __future__ import annotations

import logging
import math
import time
from datetime import timezone
from email.utils import parsedate_to_datetime
from typing import Callable, List, Optional
from urllib.error import HTTPError

from ..models import NewsItem
from .base import Collector

log = logging.getLogger(__name__)

THROTTLE_CODES = (429, 503)


def parse_retry_after(value: Optional[str], now_wall: float) -> Optional[float]:
    """Seconds to wait from a ``Retry-After`` header (delta or HTTP date)."""
    if not value:
        return None
    value = value.strip()
    try:
        seconds = float(value)
    except ValueError:
        seconds = None
    if seconds is not None:
        return max(0.0, seconds) if math.isfinite(seconds) else None
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when is None:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return max(0.0, when.timestamp() - now_wall)


class RateLimitedCollector(Collector):
    """Wraps a collector with a minimum interval and failure backoff."""

    def __init__(
        self,
        inner: Collector,
        *,
        min_interval: float = 0.0,
        backoff_base: float = 60.0,
        max_backoff: float = 3600.0,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        if min_interval < 0 or backoff_base < 0 or max_backoff < 0:
            raise ValueError("rate limit intervals must not be negative")
        self.inner = inner
        self.name = inner.name
        if hasattr(inner, "feed_url"):
            self.feed_url = inner.feed_url
        self.min_interval = min_interval
        self.backoff_base = backoff_base
        self.max_backoff = max_backoff
        self._clock = clock
        self._wall = wall_clock
        self._next_allowed = float("-inf")
        self.consecutive_failures = 0
        self.skipped_calls = 0

    def waiting(self) -> float:
        """Seconds until this source may be fetched again (0 if ready)."""
        return max(0.0, self._next_allowed - self._clock())

    def _backoff(self, exc: BaseException) -> float:
        if isinstance(exc, HTTPError) and exc.code in THROTTLE_CODES:
            headers = getattr(exc, "headers", None)
            retry = parse_retry_after(headers.get("Retry-After") if headers else None, self._wall())
            if retry is not None:
                return min(retry, self.max_backoff) if self.max_backoff else retry
        if self.backoff_base <= 0:
            return 0.0
        delay = self.backoff_base * (2 ** (self.consecutive_failures - 1))
        return min(delay, self.max_backoff) if self.max_backoff else delay

    def collect(self) -> List[NewsItem]:
        wait = self.waiting()
        if wait > 0:
            self.skipped_calls += 1
            log.debug("skipping %s for %.0fs (rate limit / backoff)", self.name, wait,
                      extra={"source": self.name, "wait": round(wait, 1)})
            return []
        now = self._clock()
        try:
            items = self.inner.collect()
        except Exception as exc:
            self.consecutive_failures += 1
            delay = self._backoff(exc)
            self._next_allowed = self._clock() + delay
            if delay:
                log.info("%s backing off for %.0fs after %s", self.name, delay, type(exc).__name__,
                         extra={"source": self.name, "backoff": round(delay, 1),
                                "failures": self.consecutive_failures})
            raise
        self.consecutive_failures = 0
        self._next_allowed = now + self.min_interval if self.min_interval else float("-inf")
        return items

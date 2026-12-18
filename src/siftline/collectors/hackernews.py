"""Hacker News collector using the official Firebase API.

https://github.com/HackerNews/API — no key needed. One request fetches the
story id list, then one request per story. A story that fails to load or is
not a usable story (deleted, dead, a job post with no link) is skipped so one
bad item never sinks the whole source.
"""
from __future__ import annotations

import json
import logging
import urllib.request
from datetime import datetime, timezone
from typing import Callable, List, Optional

from ..models import NewsItem
from .base import Collector

log = logging.getLogger(__name__)

API_BASE = "https://hacker-news.firebaseio.com/v0"
FEEDS = ("top", "new", "best")


def _fetch_json(url: str, timeout: float = 10.0):
    req = urllib.request.Request(url, headers={"User-Agent": "siftline/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def item_to_news(data: Optional[dict]) -> Optional[NewsItem]:
    """Map one HN API item to a NewsItem, or None if it isn't a usable story."""
    if not isinstance(data, dict) or data.get("type") != "story":
        return None
    if data.get("deleted") or data.get("dead"):
        return None
    title = (data.get("title") or "").strip()
    if not title or "id" not in data:
        return None
    discussion = f"https://news.ycombinator.com/item?id={data['id']}"
    published = None
    if isinstance(data.get("time"), (int, float)):
        published = datetime.fromtimestamp(data["time"], tz=timezone.utc)
    return NewsItem(
        source="hackernews",
        title=title,
        # Ask HN / text posts have no url; the discussion page is the link.
        url=(data.get("url") or discussion).strip(),
        summary="",
        published_at=published,
        extra={
            "hn_id": data["id"],
            "score": data.get("score", 0),
            "comments": data.get("descendants", 0),
            "by": data.get("by", ""),
            "discussion_url": discussion,
        },
    )


class HackerNewsCollector(Collector):
    """Collects the first ``limit`` stories of one HN list (top/new/best)."""

    name = "hackernews"

    def __init__(
        self,
        feed: str = "top",
        limit: int = 30,
        min_score: int = 0,
        fetch_json: Callable[[str], object] = _fetch_json,
        api_base: str = API_BASE,
    ) -> None:
        if feed not in FEEDS:
            raise ValueError(f"feed must be one of {', '.join(FEEDS)}")
        if limit <= 0:
            raise ValueError("limit must be positive")
        self.feed = feed
        self.limit = limit
        self.min_score = min_score
        self._fetch = fetch_json
        self._base = api_base.rstrip("/")

    def collect(self) -> List[NewsItem]:
        # Failing to get the id list fails the whole source (pipeline isolates it).
        ids = self._fetch(f"{self._base}/{self.feed}stories.json")
        if not isinstance(ids, list):
            raise ValueError("unexpected Hacker News id list")
        items: List[NewsItem] = []
        skipped = 0
        for story_id in ids[: self.limit]:
            try:
                item = item_to_news(self._fetch(f"{self._base}/item/{story_id}.json"))
            except Exception as exc:  # per-item isolation
                log.debug("hn item %s failed: %s", story_id, exc)
                skipped += 1
                continue
            if item is None or item.extra.get("score", 0) < self.min_score:
                continue
            items.append(item)
        if skipped:
            log.warning("skipped %d hacker news items that failed to load", skipped)
        return items

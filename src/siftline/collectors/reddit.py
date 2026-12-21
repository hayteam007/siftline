"""Reddit collector using public subreddit JSON listings.

Fetches ``https://www.reddit.com/r/<subreddit>/<sort>.json?limit=<n>&raw_json=1``
with a descriptive User-Agent header — no OAuth key required for public
subreddits. Stickied mod posts and removed/deleted entries are skipped by
default; link posts use the destination URL while self posts link to the
Reddit discussion and include a short trimmed excerpt of ``selftext`` as the
summary.
"""
from __future__ import annotations

import json
import re
import urllib.request
from datetime import datetime, timezone
from typing import Callable, List, Optional

from ..models import NewsItem
from .base import Collector

API_BASE = "https://www.reddit.com"
SORTS = ("hot", "new", "top", "rising")
MAX_LIMIT = 100
DEFAULT_USER_AGENT = "siftline/0.1 (+https://github.com/hayteam007/siftline)"
_SUBREDDIT_RE = re.compile(r"^[A-Za-z0-9_]{2,50}$")
_SUMMARY_MAX_CHARS = 500


def normalize_subreddit(raw: str) -> str:
    """Strip whitespace and optional leading ``r/`` or ``/r/`` and validate."""
    name = raw.strip()
    if name.startswith("/"):
        name = name[1:]
    if name.lower().startswith("r/"):
        name = name[2:]
    name = name.strip("/")
    if not _SUBREDDIT_RE.match(name):
        raise ValueError(f"invalid subreddit name: {raw!r}")
    return name


def _fetch_json(url: str, timeout: float = 10.0, user_agent: str = DEFAULT_USER_AGENT):
    req = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _trim_summary(text: str, max_chars: int = _SUMMARY_MAX_CHARS) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[: max_chars - 1].rstrip() + "…"


def post_to_news(
    data: Optional[dict],
    *,
    subreddit: str = "",
    include_stickied: bool = False,
    base_url: str = API_BASE,
) -> Optional[NewsItem]:
    """Map one Reddit listing child's ``data`` dict to a NewsItem, or None."""
    if not isinstance(data, dict):
        return None
    if not include_stickied and data.get("stickied"):
        return None
    if data.get("removed_by_category"):
        return None
    title = (data.get("title") or "").strip()
    if not title:
        return None

    sub = (data.get("subreddit") or subreddit or "").strip()
    permalink = (data.get("permalink") or "").strip()
    base = base_url.rstrip("/")
    discussion = f"{base}{permalink}" if permalink.startswith("/") else permalink

    is_self = bool(data.get("is_self"))
    if is_self:
        url = discussion
        summary = _trim_summary(data.get("selftext") or "")
    else:
        raw_url = (data.get("url_overridden_by_dest") or data.get("url") or discussion).strip()
        if raw_url.startswith("/"):
            url = f"{base}{raw_url}"
        else:
            url = raw_url
        summary = ""

    if not url:
        return None

    published = None
    created = data.get("created_utc")
    if isinstance(created, (int, float)):
        published = datetime.fromtimestamp(created, tz=timezone.utc)

    score = data.get("score")
    score_val = int(score) if isinstance(score, (int, float)) else 0
    comments = data.get("num_comments")
    comments_val = int(comments) if isinstance(comments, (int, float)) else 0

    return NewsItem(
        source=f"reddit:r/{sub}" if sub else "reddit",
        title=title,
        url=url,
        summary=summary,
        published_at=published,
        extra={
            "reddit_id": data.get("id", ""),
            "subreddit": sub,
            "score": score_val,
            "comments": comments_val,
            "author": data.get("author") or "",
            "discussion_url": discussion,
            "is_self": is_self,
            "flair": data.get("link_flair_text") or "",
        },
    )


class RedditCollector(Collector):
    """Collects posts from one public subreddit listing."""

    def __init__(
        self,
        subreddit: str,
        sort: str = "hot",
        limit: int = 25,
        min_score: int = 0,
        include_stickied: bool = False,
        fetch_json: Callable[[str], object] = _fetch_json,
        api_base: str = API_BASE,
    ) -> None:
        self.subreddit = normalize_subreddit(subreddit)
        if sort not in SORTS:
            raise ValueError(f"sort must be one of {', '.join(SORTS)}")
        if not 1 <= limit <= MAX_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_LIMIT}")
        self.name = f"reddit:r/{self.subreddit}"
        self.sort = sort
        self.limit = limit
        self.min_score = min_score
        self.include_stickied = include_stickied
        self._fetch = fetch_json
        self._base = api_base.rstrip("/")

    def collect(self) -> List[NewsItem]:
        url = f"{self._base}/r/{self.subreddit}/{self.sort}.json?limit={self.limit}&raw_json=1"
        payload = self._fetch(url)
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), dict):
            raise ValueError(f"unexpected Reddit listing payload for r/{self.subreddit}")
        children = payload["data"].get("children")
        if not isinstance(children, list):
            raise ValueError(f"unexpected Reddit children list for r/{self.subreddit}")

        items: List[NewsItem] = []
        for child in children:
            if not isinstance(child, dict) or child.get("kind") != "t3":
                continue
            item = post_to_news(
                child.get("data"),
                subreddit=self.subreddit,
                include_stickied=self.include_stickied,
                base_url=self._base,
            )
            if item is None or item.extra.get("score", 0) < self.min_score:
                continue
            items.append(item)
        return items

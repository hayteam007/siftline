"""X (Twitter) collector using the official X API v2 recent search endpoint.

Fetches ``https://api.x.com/2/tweets/search/recent`` with Bearer token auth.
Supports arbitrary search queries as well as per-username queries via
``username_query()`` (``from:<user> -is:retweet``). Authors are resolved from
``includes.users`` to build canonical ``https://x.com/<user>/status/<id>``
links (falling back to ``https://x.com/i/web/status/<id>`` when the expansion
is absent).
"""
from __future__ import annotations

import json
import math
import re
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from typing import Callable, List, Mapping, Optional

from ..models import NewsItem
from .base import Collector

API_BASE = "https://api.x.com/2"
MIN_LIMIT = 10
MAX_LIMIT = 100
DEFAULT_USER_AGENT = "siftline/0.1 (+https://github.com/hayteam007/siftline)"
_USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")
_TITLE_MAX_CHARS = 120
_SUMMARY_MAX_CHARS = 500


def normalize_username(raw: str) -> str:
    """Strip whitespace and an optional leading ``@`` and validate an X handle."""
    handle = raw.strip()
    if handle.startswith("@"):
        handle = handle[1:]
    if not _USERNAME_RE.match(handle):
        raise ValueError(f"invalid X username: {raw!r}")
    return handle


def username_query(username: str, *, include_retweets: bool = False) -> str:
    """Build a recent-search query for posts authored by ``username``."""
    handle = normalize_username(username)
    return f"from:{handle}" if include_retweets else f"from:{handle} -is:retweet"


def _fetch_json(
    url: str,
    *,
    bearer_token: str,
    timeout: float = 10.0,
    user_agent: str = DEFAULT_USER_AGENT,
):
    headers = {
        "Authorization": f"Bearer {bearer_token}",
        "User-Agent": user_agent,
    }
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _trim(text: str, max_chars: int) -> str:
    collapsed = " ".join(text.split())
    if len(collapsed) <= max_chars:
        return collapsed
    return collapsed[: max_chars - 1].rstrip() + "…"


def _extract_title_and_summary(text: str) -> tuple[str, str]:
    """Derive a concise title and optional summary from tweet text."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return "", ""
    first_line = " ".join(lines[0].split())
    title = _trim(first_line, _TITLE_MAX_CHARS)
    full = " ".join(text.split())
    summary = _trim(full, _SUMMARY_MAX_CHARS) if full != title else ""
    return title, summary


def _parse_created_at(raw: object) -> Optional[datetime]:
    if not isinstance(raw, str) or not raw.strip():
        return None
    value = raw.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _int_metric(metrics: Mapping[str, object], key: str) -> int:
    """Read a non-negative engagement count, treating bad values as 0.

    Non-finite floats (``inf``/``nan``) and booleans are ignored so one odd
    ``public_metrics`` entry cannot fail the whole batch.
    """
    val = metrics.get(key)
    if isinstance(val, bool) or not isinstance(val, (int, float)):
        return 0
    if isinstance(val, float) and not math.isfinite(val):
        return 0
    return max(0, int(val))


def tweet_to_news(
    tweet: Optional[dict],
    *,
    users_by_id: Optional[Mapping[str, dict]] = None,
    query: str = "",
) -> Optional[NewsItem]:
    """Map one X API v2 tweet object to a NewsItem, or None if unusable."""
    if not isinstance(tweet, dict):
        return None
    tweet_id = str(tweet.get("id") or "").strip()
    if not tweet_id:
        return None
    raw_text = tweet.get("text")
    if not isinstance(raw_text, str):
        return None
    title, summary = _extract_title_and_summary(raw_text)
    if not title:
        return None

    author_id = str(tweet.get("author_id") or "").strip()
    user = (users_by_id or {}).get(author_id) if author_id else None
    username = ""
    author_name = ""
    if isinstance(user, dict):
        username = str(user.get("username") or "").strip()
        author_name = str(user.get("name") or "").strip()

    if username:
        url = f"https://x.com/{username}/status/{tweet_id}"
        source = f"x:@{username}"
    else:
        url = f"https://x.com/i/web/status/{tweet_id}"
        source = "x"

    metrics = tweet.get("public_metrics")
    if not isinstance(metrics, dict):
        metrics = {}
    likes = _int_metric(metrics, "like_count")
    retweets = _int_metric(metrics, "retweet_count")
    replies = _int_metric(metrics, "reply_count")

    return NewsItem(
        source=source,
        title=title,
        url=url,
        summary=summary,
        published_at=_parse_created_at(tweet.get("created_at")),
        extra={
            "tweet_id": tweet_id,
            "author_id": author_id,
            "username": username,
            "author_name": author_name,
            "likes": likes,
            "retweets": retweets,
            "replies": replies,
            "query": query,
        },
    )


class XCollector(Collector):
    """Collects recent posts matching one X API v2 search query."""

    def __init__(
        self,
        query: str,
        bearer_token: Optional[str] = None,
        *,
        limit: int = 20,
        min_likes: int = 0,
        label: Optional[str] = None,
        fetch_json: Optional[Callable[[str], object]] = None,
        api_base: str = API_BASE,
    ) -> None:
        cleaned = (query or "").strip()
        if not cleaned:
            raise ValueError("X query must not be empty")
        if not MIN_LIMIT <= limit <= MAX_LIMIT:
            raise ValueError(f"limit must be between {MIN_LIMIT} and {MAX_LIMIT}")
        if min_likes < 0:
            raise ValueError("min_likes must not be negative")
        token = (bearer_token or "").strip()
        if fetch_json is None and not token:
            raise ValueError("bearer_token is required when using the default X HTTP fetcher")

        self.query = cleaned
        self.limit = limit
        self.min_likes = min_likes
        self.name = f"x:{label or cleaned}"
        self._bearer_token = token
        self._fetch = fetch_json or (lambda url: _fetch_json(url, bearer_token=self._bearer_token))
        self._base = api_base.rstrip("/")

    def build_url(self) -> str:
        params = urllib.parse.urlencode(
            {
                "query": self.query,
                "max_results": self.limit,
                "tweet.fields": "created_at,public_metrics,author_id",
                "expansions": "author_id",
                "user.fields": "username,name",
            }
        )
        return f"{self._base}/tweets/search/recent?{params}"

    def collect(self) -> List[NewsItem]:
        payload = self._fetch(self.build_url())
        if not isinstance(payload, dict):
            raise ValueError(f"unexpected X search payload for {self.name}")

        raw_tweets = payload.get("data")
        if raw_tweets is None:
            meta = payload.get("meta")
            if isinstance(meta, dict) and meta.get("result_count") == 0:
                return []
            raise ValueError(f"unexpected X search payload without data for {self.name}")
        if not isinstance(raw_tweets, list):
            raise ValueError(f"unexpected X tweets list for {self.name}")

        users_by_id: dict[str, dict] = {}
        includes = payload.get("includes")
        if isinstance(includes, dict) and isinstance(includes.get("users"), list):
            for user in includes["users"]:
                if isinstance(user, dict) and user.get("id"):
                    users_by_id[str(user["id"])] = user

        items: List[NewsItem] = []
        for tweet in raw_tweets:
            item = tweet_to_news(tweet, users_by_id=users_by_id, query=self.query)
            if item is None or item.extra.get("likes", 0) < self.min_likes:
                continue
            items.append(item)
        return items

"""Configuration loaded from environment variables.

Secrets (Telegram token, LLM key) are never hard-coded; they come from the
environment so they stay out of the repository.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping, Optional

from .collectors.reddit import MAX_LIMIT as REDDIT_MAX_LIMIT
from .collectors.reddit import SORTS as REDDIT_SORTS
from .collectors.reddit import normalize_subreddit
from .collectors.x import MAX_LIMIT as X_MAX_LIMIT
from .collectors.x import MIN_LIMIT as X_MIN_LIMIT
from .collectors.x import normalize_username
from .publish.telegram import is_valid_chat_id
from .scoring.llm import DEFAULT_BASE_URL as LLM_DEFAULT_BASE_URL
from .scoring.llm import MAX_BATCH_SIZE as LLM_MAX_BATCH_SIZE

#: values accepted by SIFTLINE_SCORER
SCORERS = ("passthrough", "heuristic", "llm")


def _split_csv(value: Optional[str]) -> list[str]:
    if not value:
        return []
    return [part.strip() for part in value.split(",") if part.strip()]


@dataclass(frozen=True)
class Config:
    rss_feeds: list[str] = field(default_factory=list)
    poll_interval_seconds: int = 300
    importance_threshold: float = 0.7
    telegram_bot_token: Optional[str] = None
    telegram_channel_id: Optional[str] = None
    llm_api_key: Optional[str] = None
    llm_model: str = "default"
    llm_base_url: str = LLM_DEFAULT_BASE_URL
    llm_batch_size: int = 10
    llm_max_retries: int = 2
    llm_timeout: float = 30.0
    scorer: str = "passthrough"
    score_keywords: list[str] = field(default_factory=list)
    db_path: Optional[str] = None
    log_format: str = "text"
    seen_ttl_days: Optional[float] = None
    hn_feed: Optional[str] = None
    hn_limit: int = 30
    hn_min_score: int = 0
    reddit_subreddits: list[str] = field(default_factory=list)
    reddit_sort: str = "hot"
    reddit_limit: int = 25
    reddit_min_score: int = 0
    x_bearer_token: Optional[str] = None
    x_queries: list[str] = field(default_factory=list)
    x_usernames: list[str] = field(default_factory=list)
    x_limit: int = 20
    x_min_likes: int = 0
    source_min_interval: float = 0.0
    source_backoff_base: float = 60.0
    source_max_backoff: float = 3600.0

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Config":
        env = os.environ if env is None else env
        raw_subs = _split_csv(env.get("SIFTLINE_REDDIT_SUBREDDITS"))
        raw_x_users = _split_csv(env.get("SIFTLINE_X_USERNAMES"))
        cfg = cls(
            rss_feeds=_split_csv(env.get("SIFTLINE_RSS_FEEDS")),
            poll_interval_seconds=int(env.get("SIFTLINE_POLL_INTERVAL", "300")),
            importance_threshold=float(env.get("SIFTLINE_IMPORTANCE_THRESHOLD", "0.7")),
            telegram_bot_token=env.get("SIFTLINE_TELEGRAM_BOT_TOKEN"),
            telegram_channel_id=env.get("SIFTLINE_TELEGRAM_CHANNEL_ID"),
            llm_api_key=(env.get("SIFTLINE_LLM_API_KEY") or "").strip() or None,
            llm_model=env.get("SIFTLINE_LLM_MODEL", "default").strip() or "default",
            llm_base_url=(env.get("SIFTLINE_LLM_BASE_URL") or "").strip() or LLM_DEFAULT_BASE_URL,
            llm_batch_size=int(env.get("SIFTLINE_LLM_BATCH_SIZE", "10")),
            llm_max_retries=int(env.get("SIFTLINE_LLM_MAX_RETRIES", "2")),
            llm_timeout=float(env.get("SIFTLINE_LLM_TIMEOUT", "30")),
            scorer=env.get("SIFTLINE_SCORER", "passthrough").strip().lower() or "passthrough",
            score_keywords=_split_csv(env.get("SIFTLINE_SCORE_KEYWORDS")),
            db_path=env.get("SIFTLINE_DB_PATH") or None,
            log_format=env.get("SIFTLINE_LOG_FORMAT", "text").strip().lower(),
            seen_ttl_days=float(env["SIFTLINE_SEEN_TTL_DAYS"]) if env.get("SIFTLINE_SEEN_TTL_DAYS") else None,
            hn_feed=(env.get("SIFTLINE_HN_FEED") or "").strip().lower() or None,
            hn_limit=int(env.get("SIFTLINE_HN_LIMIT", "30")),
            hn_min_score=int(env.get("SIFTLINE_HN_MIN_SCORE", "0")),
            reddit_subreddits=[normalize_subreddit(s) for s in raw_subs],
            reddit_sort=env.get("SIFTLINE_REDDIT_SORT", "hot").strip().lower(),
            reddit_limit=int(env.get("SIFTLINE_REDDIT_LIMIT", "25")),
            reddit_min_score=int(env.get("SIFTLINE_REDDIT_MIN_SCORE", "0")),
            x_bearer_token=(env.get("SIFTLINE_X_BEARER_TOKEN") or "").strip() or None,
            x_queries=_split_csv(env.get("SIFTLINE_X_QUERIES")),
            x_usernames=[normalize_username(u) for u in raw_x_users],
            x_limit=int(env.get("SIFTLINE_X_LIMIT", "20")),
            x_min_likes=int(env.get("SIFTLINE_X_MIN_LIKES", "0")),
            source_min_interval=float(env.get("SIFTLINE_SOURCE_MIN_INTERVAL", "0")),
            source_backoff_base=float(env.get("SIFTLINE_SOURCE_BACKOFF_BASE", "60")),
            source_max_backoff=float(env.get("SIFTLINE_SOURCE_MAX_BACKOFF", "3600")),
        )
        cfg.validate()
        return cfg

    def validate(self) -> None:
        if self.poll_interval_seconds <= 0:
            raise ValueError("poll_interval_seconds must be positive")
        if not 0.0 <= self.importance_threshold <= 1.0:
            raise ValueError("importance_threshold must be between 0 and 1")
        if self.seen_ttl_days is not None and self.seen_ttl_days <= 0:
            raise ValueError("seen_ttl_days must be positive")
        if self.scorer not in SCORERS:
            raise ValueError(f"scorer must be one of {', '.join(SCORERS)}")
        if not 1 <= self.llm_batch_size <= LLM_MAX_BATCH_SIZE:
            raise ValueError(f"llm_batch_size must be between 1 and {LLM_MAX_BATCH_SIZE}")
        if self.llm_max_retries < 0:
            raise ValueError("llm_max_retries must not be negative")
        if not self.llm_timeout > 0:
            raise ValueError("llm_timeout must be positive")
        if not self.llm_base_url.startswith(("https://", "http://")):
            raise ValueError("llm_base_url must be an http(s) URL")
        if bool(self.telegram_bot_token) != bool(self.telegram_channel_id):
            raise ValueError("set both SIFTLINE_TELEGRAM_BOT_TOKEN and SIFTLINE_TELEGRAM_CHANNEL_ID, or neither")
        if self.telegram_channel_id and not is_valid_chat_id(self.telegram_channel_id):
            raise ValueError("telegram_channel_id must be @channelname or a numeric chat id")
        if self.log_format not in ("text", "json"):
            raise ValueError("log_format must be 'text' or 'json'")
        if self.hn_feed is not None and self.hn_feed not in ("top", "new", "best"):
            raise ValueError("hn_feed must be 'top', 'new' or 'best'")
        if self.hn_limit <= 0:
            raise ValueError("hn_limit must be positive")
        if self.reddit_sort not in REDDIT_SORTS:
            raise ValueError(f"reddit_sort must be one of {', '.join(REDDIT_SORTS)}")
        if not 1 <= self.reddit_limit <= REDDIT_MAX_LIMIT:
            raise ValueError(f"reddit_limit must be between 1 and {REDDIT_MAX_LIMIT}")
        if not X_MIN_LIMIT <= self.x_limit <= X_MAX_LIMIT:
            raise ValueError(f"x_limit must be between {X_MIN_LIMIT} and {X_MAX_LIMIT}")
        if self.x_min_likes < 0:
            raise ValueError("x_min_likes must not be negative")
        for name in ("source_min_interval", "source_backoff_base", "source_max_backoff"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must not be negative")

    @property
    def x_enabled(self) -> bool:
        return bool(self.x_bearer_token and (self.x_queries or self.x_usernames))

    @property
    def telegram_enabled(self) -> bool:
        return bool(self.telegram_bot_token and self.telegram_channel_id)

    @property
    def has_sources(self) -> bool:
        return bool(self.rss_feeds or self.hn_feed or self.reddit_subreddits or self.x_enabled)

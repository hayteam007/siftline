"""Configuration loaded from environment variables.

Secrets (Telegram token, LLM key) are never hard-coded; they come from the
environment so they stay out of the repository.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Mapping, Optional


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
    db_path: Optional[str] = None
    log_format: str = "text"
    seen_ttl_days: Optional[float] = None

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "Config":
        env = os.environ if env is None else env
        cfg = cls(
            rss_feeds=_split_csv(env.get("SIFTLINE_RSS_FEEDS")),
            poll_interval_seconds=int(env.get("SIFTLINE_POLL_INTERVAL", "300")),
            importance_threshold=float(env.get("SIFTLINE_IMPORTANCE_THRESHOLD", "0.7")),
            telegram_bot_token=env.get("SIFTLINE_TELEGRAM_BOT_TOKEN"),
            telegram_channel_id=env.get("SIFTLINE_TELEGRAM_CHANNEL_ID"),
            llm_api_key=env.get("SIFTLINE_LLM_API_KEY"),
            llm_model=env.get("SIFTLINE_LLM_MODEL", "default"),
            db_path=env.get("SIFTLINE_DB_PATH") or None,
            log_format=env.get("SIFTLINE_LOG_FORMAT", "text").strip().lower(),
            seen_ttl_days=float(env["SIFTLINE_SEEN_TTL_DAYS"]) if env.get("SIFTLINE_SEEN_TTL_DAYS") else None,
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
        if self.log_format not in ("text", "json"):
            raise ValueError("log_format must be 'text' or 'json'")

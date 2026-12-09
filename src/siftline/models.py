"""Shared data models."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass(frozen=True)
class NewsItem:
    """A single news item collected from any platform."""

    source: str
    title: str
    url: str
    summary: str = ""
    published_at: Optional[datetime] = None
    extra: dict = field(default_factory=dict, compare=False, hash=False)

    @property
    def fingerprint(self) -> str:
        """Stable id used for dedupe: based on source-independent URL/title."""
        basis = (self.url or self.title).strip().lower()
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]

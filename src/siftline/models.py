"""Shared data models."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

#: query parameters that only track where a click came from
_TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid", "ref", "ref_src"}


def normalize_url(url: str) -> str:
    """Canonical form of ``url`` so the same story maps to one fingerprint.

    Lower-cases scheme and host, drops ``www.``, the fragment, a trailing
    slash and ``utm_*``/common tracking parameters, and sorts what is left of
    the query string.
    """
    url = (url or "").strip()
    if not url:
        return ""
    parts = urlsplit(url)
    host = parts.netloc.lower()
    if host.startswith("www."):
        host = host[4:]
    query = sorted(
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm_") and k.lower() not in _TRACKING_PARAMS
    )
    path = parts.path.rstrip("/") or ""
    scheme = parts.scheme.lower()
    if scheme == "http":
        scheme = "https"
    return urlunsplit((scheme, host, path, urlencode(query), ""))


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
        basis = normalize_url(self.url) or self.title.strip().lower()
        return hashlib.sha256(basis.encode("utf-8")).hexdigest()[:16]

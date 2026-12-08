"""RSS 2.0 / Atom collector using only the standard library."""
from __future__ import annotations

import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Callable, List, Optional

from ..models import NewsItem
from .base import Collector

_ATOM = "{http://www.w3.org/2005/Atom}"


def _fetch(url: str, timeout: float = 15.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "siftline/0.1"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return resp.read().decode("utf-8", errors="replace")


def _parse_date(text: Optional[str]) -> Optional[datetime]:
    if not text:
        return None
    text = text.strip()
    try:
        dt = parsedate_to_datetime(text)  # RSS (RFC 822)
    except (TypeError, ValueError):
        try:
            dt = datetime.fromisoformat(text.replace("Z", "+00:00"))  # Atom
        except ValueError:
            return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _text(el: Optional[ET.Element]) -> str:
    return (el.text or "").strip() if el is not None else ""


def parse_feed(xml_text: str, source: str) -> List[NewsItem]:
    """Parse an RSS or Atom document into NewsItems."""
    root = ET.fromstring(xml_text)
    items: List[NewsItem] = []

    for item in root.iter("item"):  # RSS
        items.append(
            NewsItem(
                source=source,
                title=_text(item.find("title")),
                url=_text(item.find("link")),
                summary=_text(item.find("description")),
                published_at=_parse_date(_text(item.find("pubDate"))),
            )
        )

    for entry in root.iter(f"{_ATOM}entry"):  # Atom
        link = entry.find(f"{_ATOM}link")
        url = link.get("href", "") if link is not None else ""
        items.append(
            NewsItem(
                source=source,
                title=_text(entry.find(f"{_ATOM}title")),
                url=url,
                summary=_text(entry.find(f"{_ATOM}summary")),
                published_at=_parse_date(
                    _text(entry.find(f"{_ATOM}updated"))
                    or _text(entry.find(f"{_ATOM}published"))
                ),
            )
        )

    return [i for i in items if i.title and i.url]


class RssCollector(Collector):
    name = "rss"

    def __init__(self, feed_url: str, fetch: Callable[[str], str] = _fetch):
        self.feed_url = feed_url
        self._fetch = fetch

    def collect(self) -> List[NewsItem]:
        return parse_feed(self._fetch(self.feed_url), source=f"rss:{self.feed_url}")

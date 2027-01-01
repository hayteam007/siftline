"""Telegram publisher: posts important items to a channel via the Bot API.

Each item becomes one ``sendMessage`` call with ``parse_mode=HTML``. The text
is built by :func:`format_message` (bold title, summary, link, source and
score), with every user-supplied piece HTML-escaped so titles containing
``<`` or ``&`` can't break Telegram's parser.

The HTTP call goes through an injectable ``transport`` so tests run offline.
Errors raise :class:`TelegramError`, which the pipeline treats as a failed
publish (the item is retried next cycle). ``retry_after`` carries Telegram's
flood-control hint when it answers 429. The bot token is part of the request
URL, so it never appears in error messages or ``repr``.
"""
from __future__ import annotations

import html
import http.client
import json
import re
import socket
import urllib.error
import urllib.request
from typing import Callable, Optional, Tuple

from ..scoring import ScoredItem
from .base import Publisher

API_BASE = "https://api.telegram.org"
#: Telegram's limit on a message's text, in characters after entity parsing
MAX_MESSAGE_LENGTH = 4096
_CHAT_ID = re.compile(r"^(@[A-Za-z][A-Za-z0-9_]{3,}|-?\d+)$")

#: (url, json body, timeout) -> (HTTP status, response body)
Transport = Callable[[str, bytes, float], Tuple[int, str]]


class TelegramError(Exception):
    """``sendMessage`` failed; ``retry_after`` is set when Telegram rate-limits us."""

    def __init__(self, message: str, *, status: Optional[int] = None,
                 retry_after: Optional[float] = None) -> None:
        super().__init__(message)
        self.status = status
        self.retry_after = retry_after


def is_valid_chat_id(chat_id: str) -> bool:
    """``@channelusername`` or a numeric chat id such as ``-1001234567890``."""
    return bool(_CHAT_ID.match(chat_id or ""))


def _truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def format_message(scored: ScoredItem, max_length: int = MAX_MESSAGE_LENGTH) -> str:
    """Render ``scored`` as Telegram HTML: title, summary, link, source and score.

    The summary (the scorer's, else the item's own) is shortened so the whole
    message fits in ``max_length`` characters; truncation happens before
    escaping so an entity like ``&amp;`` is never cut in half.
    """
    item = scored.item
    title = _truncate(" ".join(item.title.split()), 300)
    summary = " ".join((scored.summary or item.summary or "").split())
    footer_parts = []
    if item.url:
        footer_parts.append(f'<a href="{html.escape(item.url, quote=True)}">Read more</a>')
    footer_parts.append(html.escape(item.source))
    footer_parts.append(f"importance {scored.score:.2f}")
    head = f"<b>{html.escape(title)}</b>"
    footer = " · ".join(footer_parts)
    if summary:
        # escaping only lengthens text, so shrink the raw summary until its
        # escaped form fits the space left by the title and footer
        budget = max_length - len(head) - len(footer) - 4
        text = _truncate(summary, max(budget, 0))
        while text and len(html.escape(text)) > budget:
            text = _truncate(text, len(text) - max(1, len(html.escape(text)) - budget))
        if text:
            return f"{head}\n\n{html.escape(text)}\n\n{footer}"
    return f"{head}\n\n{footer}"


def urllib_transport(url: str, body: bytes, timeout: float) -> Tuple[int, str]:
    """POST JSON with urllib; return (status, body) even for HTTP error codes."""
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        # Telegram explains errors in a JSON body, so hand it back for parsing
        try:
            text = exc.read().decode("utf-8", errors="replace")
        except (OSError, http.client.HTTPException):
            text = ""
        return exc.code, text
    except (OSError, http.client.HTTPException) as exc:
        # only the exception type: messages could echo the URL holding the token
        raise TelegramError(f"Telegram request failed: {type(exc).__name__}") from None


class TelegramPublisher(Publisher):
    """Sends each item to ``chat_id`` (a channel the bot can post in)."""

    def __init__(
        self,
        token: str,
        chat_id: str,
        *,
        transport: Optional[Transport] = None,
        timeout: float = 10.0,
        disable_preview: bool = False,
        api_base: str = API_BASE,
    ) -> None:
        if not token:
            raise ValueError("Telegram bot token is required")
        if not is_valid_chat_id(chat_id):
            raise ValueError("Telegram chat id must be @channelname or a numeric id")
        if not timeout > 0:
            raise ValueError("timeout must be positive")
        self._token = token
        self.chat_id = chat_id
        self.timeout = timeout
        self.disable_preview = disable_preview
        self._api_base = api_base.rstrip("/")
        self._transport = transport or urllib_transport

    def __repr__(self) -> str:  # keep the bot token out of logs
        return f"TelegramPublisher(chat_id={self.chat_id!r})"

    def publish(self, scored: ScoredItem) -> None:
        payload = {
            "chat_id": self.chat_id,
            "text": format_message(scored),
            "parse_mode": "HTML",
            "disable_web_page_preview": self.disable_preview,
        }
        url = f"{self._api_base}/bot{self._token}/sendMessage"
        status, text = self._transport(url, json.dumps(payload).encode("utf-8"), self.timeout)
        try:
            data = json.loads(text) if text else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        if 200 <= status < 300 and data.get("ok") is True:
            return
        description = data.get("description")
        description = description.replace(self._token, "***") if isinstance(description, str) else ""
        params = data.get("parameters") if isinstance(data.get("parameters"), dict) else {}
        retry_after = params.get("retry_after")
        if isinstance(retry_after, bool) or not isinstance(retry_after, (int, float)) or not 0 <= retry_after < float("inf"):
            retry_after = None
        raise TelegramError(
            f"Telegram sendMessage failed with HTTP {status}" + (f": {description}" if description else ""),
            status=status,
            retry_after=float(retry_after) if retry_after is not None else None,
        )

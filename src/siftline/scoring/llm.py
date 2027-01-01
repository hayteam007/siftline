"""LLM-backed importance scorer (OpenAI-compatible chat completions).

Items are scored in batches: each batch becomes one chat-completion request
built by :func:`siftline.scoring.prompt.build_messages`, and the reply is
parsed by :func:`siftline.scoring.prompt.parse_scoring_response`.

Transient failures (network errors, timeouts, HTTP 429 and 5xx, and replies
that cannot be parsed) are retried with exponential backoff, honouring a
numeric ``Retry-After`` header when the server sends one. Permanent
failures (for example HTTP 401 or 400) are not retried. When a batch still
fails, it is handed to the ``fallback`` scorer (normally the heuristic
scorer) so one bad batch never stops the pipeline; without a fallback,
:class:`LLMScoringError` is raised.

Only the standard library is used. The HTTP call goes through an injectable
``transport`` so tests never touch the network.
"""
from __future__ import annotations

import http.client
import json
import logging
import math
import socket
import time
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Mapping, Optional, Sequence

from ..models import NewsItem
from .base import ScoredItem, Scorer
from .prompt import ScoringResponseError, build_messages, parse_scoring_response

log = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_BATCH_SIZE = 10
MAX_BATCH_SIZE = 50
DEFAULT_MAX_RETRIES = 2
DEFAULT_TIMEOUT = 30.0
DEFAULT_BACKOFF = 1.0
#: never sleep longer than this between attempts, whatever Retry-After says
MAX_RETRY_SLEEP = 60.0

#: HTTP statuses worth retrying
RETRYABLE_STATUSES = frozenset({408, 409, 429, 500, 502, 503, 504})


class LLMError(Exception):
    """One request to the LLM failed.

    ``retryable`` says whether trying again might help; ``retry_after`` is
    the server-requested delay in seconds, if any.
    """

    def __init__(self, message: str, *, status: Optional[int] = None,
                 retryable: bool = True, retry_after: Optional[float] = None) -> None:
        super().__init__(message)
        self.status = status
        self.retryable = retryable
        self.retry_after = retry_after


class LLMScoringError(RuntimeError):
    """A batch could not be scored and no fallback scorer was configured."""


#: transport(url, headers, body, timeout) -> response body text; raises LLMError
Transport = Callable[[str, Mapping[str, str], bytes, float], str]


def _retry_after_seconds(value: Optional[str]) -> Optional[float]:
    if not value:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return seconds


def urllib_transport(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> str:
    """POST ``body`` with urllib and return the decoded response body."""
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        status = exc.code
        raise LLMError(
            f"LLM request failed with HTTP {status}",
            status=status,
            retryable=status in RETRYABLE_STATUSES,
            retry_after=_retry_after_seconds(exc.headers.get("Retry-After") if exc.headers else None),
        ) from None
    except (urllib.error.URLError, socket.timeout, OSError) as exc:
        # URLError, timeouts, connection resets and TLS errors (ssl.SSLError)
        # are all OSError subclasses; any of them may be transient
        raise LLMError(f"LLM request failed: {exc}", retryable=True) from None
    except http.client.HTTPException as exc:
        # e.g. IncompleteRead when the connection drops mid-body
        raise LLMError(f"LLM response was cut short: {exc!r}", retryable=True) from None


def extract_message_content(text: str) -> str:
    """Pull ``choices[0].message.content`` out of a chat-completion response."""
    try:
        data = json.loads(text)
        content = data["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        raise ScoringResponseError("chat completion response has no message content") from None
    if not isinstance(content, str):
        raise ScoringResponseError("chat completion message content is not text")
    return content


class LLMScorer(Scorer):
    """Scores items with an OpenAI-compatible chat-completions endpoint."""

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        base_url: str = DEFAULT_BASE_URL,
        topics: Sequence[str] = (),
        batch_size: int = DEFAULT_BATCH_SIZE,
        max_retries: int = DEFAULT_MAX_RETRIES,
        timeout: float = DEFAULT_TIMEOUT,
        backoff: float = DEFAULT_BACKOFF,
        fallback: Optional[Scorer] = None,
        transport: Optional[Transport] = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if not api_key:
            raise ValueError("api_key is required")
        if not model:
            raise ValueError("model is required")
        if not 1 <= batch_size <= MAX_BATCH_SIZE:
            raise ValueError(f"batch_size must be between 1 and {MAX_BATCH_SIZE}")
        if max_retries < 0:
            raise ValueError("max_retries must not be negative")
        if timeout <= 0:
            raise ValueError("timeout must be positive")
        if backoff < 0:
            raise ValueError("backoff must not be negative")
        self._api_key = api_key
        self.model = model
        self.endpoint = base_url.rstrip("/") + "/chat/completions"
        self.topics = tuple(topics)
        self.batch_size = batch_size
        self.max_retries = max_retries
        self.timeout = timeout
        self.backoff = backoff
        self.fallback = fallback
        self._transport = transport or urllib_transport
        self._sleep = sleep

    def __repr__(self) -> str:  # keep the API key out of logs
        return f"LLMScorer(model={self.model!r}, endpoint={self.endpoint!r})"

    def score(self, items: Sequence[NewsItem]) -> List[ScoredItem]:
        scored: List[ScoredItem] = []
        for start in range(0, len(items), self.batch_size):
            scored.extend(self._score_batch(items[start : start + self.batch_size]))
        return scored

    def _request_body(self, batch: Sequence[NewsItem]) -> bytes:
        payload = {
            "model": self.model,
            "messages": build_messages(batch, self.topics),
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        return json.dumps(payload, ensure_ascii=False).encode("utf-8")

    def _headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "siftline/0.1",
        }

    def _score_batch(self, batch: Sequence[NewsItem]) -> List[ScoredItem]:
        body = self._request_body(batch)
        last_error: Exception = LLMError("no attempt made")
        for attempt in range(self.max_retries + 1):
            if attempt:
                self._sleep(self._delay(attempt, last_error))
            try:
                reply = self._transport(self.endpoint, self._headers(), body, self.timeout)
                return parse_scoring_response(extract_message_content(reply), batch)
            except LLMError as exc:
                last_error = exc
                log.warning("LLM scoring attempt %d/%d failed: %s",
                            attempt + 1, self.max_retries + 1, exc)
                if not exc.retryable:
                    break
            except ScoringResponseError as exc:
                last_error = exc
                log.warning("LLM scoring attempt %d/%d returned an unusable reply: %s",
                            attempt + 1, self.max_retries + 1, exc)
        if self.fallback is None:
            raise LLMScoringError(f"could not score batch of {len(batch)} items: {last_error}")
        log.warning("falling back to %s for a batch of %d items",
                    type(self.fallback).__name__, len(batch))
        return self.fallback.score(batch)

    def _delay(self, attempt: int, error: Exception) -> float:
        if isinstance(error, LLMError) and error.retry_after is not None:
            return min(error.retry_after, MAX_RETRY_SLEEP)
        return min(self.backoff * (2 ** (attempt - 1)), MAX_RETRY_SLEEP)

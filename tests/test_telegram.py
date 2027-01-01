import json

import pytest

from siftline.models import NewsItem
from siftline.publish.telegram import (
    MAX_MESSAGE_LENGTH,
    TelegramError,
    TelegramPublisher,
    format_message,
    is_valid_chat_id,
)
from siftline.scoring import ScoredItem

TOKEN = "123456:SECRET-token"


def _scored(title="Kernel 7.0 released", summary="", score=0.9, url="https://example.com/a?x=1&y=2",
            source="hn"):
    item = NewsItem(source=source, title=title, url=url, summary="item summary")
    return ScoredItem(item=item, score=score, summary=summary)


class FakeTransport:
    def __init__(self, status=200, body='{"ok": true, "result": {}}'):
        self.status, self.body, self.calls = status, body, []

    def __call__(self, url, body, timeout):
        self.calls.append((url, json.loads(body), timeout))
        return self.status, self.body


def test_format_message_has_title_summary_link_source_and_score():
    text = format_message(_scored(summary="Big release."))
    assert text.startswith("<b>Kernel 7.0 released</b>\n\nBig release.\n\n")
    assert '<a href="https://example.com/a?x=1&amp;y=2">Read more</a>' in text
    assert text.endswith(" · hn · importance 0.90")


def test_format_message_falls_back_to_item_summary_and_escapes_html():
    text = format_message(_scored(title="<script> & co", source="r/<x>"))
    assert "<b>&lt;script&gt; &amp; co</b>" in text
    assert "item summary" in text
    assert "r/&lt;x&gt;" in text


def test_format_message_without_url_or_summary():
    item = NewsItem(source="rss", title="T", url="")
    text = format_message(ScoredItem(item=item, score=0.5))
    assert text == "<b>T</b>\n\nrss · importance 0.50"


def test_format_message_truncates_long_summary_without_splitting_entities():
    text = format_message(_scored(summary="&" * 5000))
    assert len(text) <= MAX_MESSAGE_LENGTH
    body = text.split("\n\n")[1]
    assert body.endswith("…")
    assert body[:-1].replace("&amp;", "") == ""


def test_publish_sends_html_message_to_channel():
    transport = FakeTransport()
    pub = TelegramPublisher(TOKEN, "@siftline_news", transport=transport, timeout=5)
    pub.publish(_scored())
    url, payload, timeout = transport.calls[0]
    assert url == f"https://api.telegram.org/bot{TOKEN}/sendMessage"
    assert payload["chat_id"] == "@siftline_news"
    assert payload["parse_mode"] == "HTML"
    assert payload["disable_web_page_preview"] is False
    assert payload["text"].startswith("<b>Kernel 7.0 released</b>")
    assert timeout == 5


def test_publish_raises_with_retry_after_on_flood_control():
    body = json.dumps({"ok": False, "error_code": 429, "description": "Too Many Requests: retry after 7",
                       "parameters": {"retry_after": 7}})
    pub = TelegramPublisher(TOKEN, "-1001234567890", transport=FakeTransport(429, body))
    with pytest.raises(TelegramError) as exc:
        pub.publish(_scored())
    assert exc.value.status == 429
    assert exc.value.retry_after == 7.0
    assert "Too Many Requests" in str(exc.value)


@pytest.mark.parametrize("status, body", [
    (400, '{"ok": false, "description": "Bad Request: chat not found"}'),
    (200, '{"ok": false}'),
    (502, "<html>bad gateway</html>"),
    (200, "[]"),
    (429, '{"ok": false, "parameters": {"retry_after": true}}'),
])
def test_publish_raises_on_error_responses(status, body):
    pub = TelegramPublisher(TOKEN, "@siftline_news", transport=FakeTransport(status, body))
    with pytest.raises(TelegramError) as exc:
        pub.publish(_scored())
    assert exc.value.status == status
    assert exc.value.retry_after is None


def test_token_never_leaks_into_errors_or_repr():
    body = json.dumps({"ok": False, "description": f"Unauthorized bot{TOKEN}"})
    pub = TelegramPublisher(TOKEN, "@siftline_news", transport=FakeTransport(401, body))
    with pytest.raises(TelegramError) as exc:
        pub.publish(_scored())
    assert TOKEN not in str(exc.value)
    assert TOKEN not in repr(pub)


@pytest.mark.parametrize("chat_id, ok", [
    ("@siftline_news", True), ("-1001234567890", True), ("12345", True),
    ("siftline", False), ("@ab", False), ("", False), ("@bad name", False),
])
def test_chat_id_validation(chat_id, ok):
    assert is_valid_chat_id(chat_id) is ok


def test_rejects_bad_settings():
    with pytest.raises(ValueError):
        TelegramPublisher("", "@siftline_news")
    with pytest.raises(ValueError):
        TelegramPublisher(TOKEN, "not-a-chat")
    with pytest.raises(ValueError):
        TelegramPublisher(TOKEN, "@siftline_news", timeout=0)

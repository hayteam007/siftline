# siftline

Real-time news gathering from several platforms, with an LLM that picks out
what actually matters and a Telegram bot that publishes it to a channel.

> Status: early foundation. See [docs/ROADMAP.md](docs/ROADMAP.md).

## Architecture

```
 collectors ──► dedupe ──► LLM importance scoring ──► Telegram publisher
 (RSS, Reddit,   (fingerprint)  (score + short summary,    (channel posts)
  HN, X, ...)                    threshold filter)
```

1. **Collectors** (`siftline.collectors`) – one class per platform implementing
   the `Collector` interface and returning `NewsItem`s. RSS/Atom is implemented.
2. **Dedupe** (`siftline.store`) – items get a stable `fingerprint` from a
   normalized URL; a `SeenStore` (in-memory or SQLite) drops already-seen items.
3. **LLM scoring** – each new item is scored for importance; items above
   `SIFTLINE_IMPORTANCE_THRESHOLD` continue.
4. **Telegram publisher** – a bot posts the important items to a channel.

## Configuration

Environment variables (see `siftline/config.py`):

| Variable | Meaning | Default |
| --- | --- | --- |
| `SIFTLINE_RSS_FEEDS` | comma-separated feed URLs | none |
| `SIFTLINE_POLL_INTERVAL` | seconds between polls | 300 |
| `SIFTLINE_IMPORTANCE_THRESHOLD` | 0–1 cutoff for publishing | 0.7 |
| `SIFTLINE_TELEGRAM_BOT_TOKEN` | Telegram bot token | none |
| `SIFTLINE_TELEGRAM_CHANNEL_ID` | target channel (e.g. `@mychannel`) | none |
| `SIFTLINE_DB_PATH` | SQLite file for seen items (in-memory if unset) | none |
| `SIFTLINE_LLM_API_KEY` / `SIFTLINE_LLM_MODEL` | LLM access | none / `default` |

## Development

```
pip install -e ".[dev]"
pytest
```

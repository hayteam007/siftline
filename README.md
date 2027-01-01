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
   the `Collector` interface and returning `NewsItem`s. RSS/Atom, Hacker News, Reddit, and X (Twitter) are implemented.
2. **Dedupe** (`siftline.store`) – items get a stable `fingerprint` from a
   normalized URL; a `SeenStore` (in-memory or SQLite) drops already-seen items.
3. **LLM scoring** (`siftline.scoring`) – a `Scorer` gives each new item a
   0–1 importance score, a short reason, and a concise summary; items at or
   above `SIFTLINE_IMPORTANCE_THRESHOLD` continue. `SIFTLINE_SCORER=llm` uses
   `LLMScorer`, which sends items in batches to any OpenAI-compatible
   chat-completions API (`SIFTLINE_LLM_BASE_URL`), retries timeouts, 429/5xx
   and unparseable replies with backoff, and scores a batch that still fails
   with the heuristic scorer instead. `SIFTLINE_SCORER=heuristic` uses
   `HeuristicScorer` directly, which scores items from keyword matches
   (`SIFTLINE_SCORE_KEYWORDS`, also passed to the LLM as topics of interest)
   and engagement (HN/Reddit points and comments, X likes, retweets and
   replies). `PassThroughScorer` (the default) lets everything through.
   `siftline.scoring.prompt` holds the LLM prompt (system rubric plus a JSON
   batch) and the parser for the model's structured JSON reply.
4. **Telegram publisher** (`siftline.publish`) – `TelegramPublisher` posts each
   item to a channel with the Bot API `sendMessage` (HTML: bold title, summary,
   link, source and score, all escaped and kept under Telegram's 4096-character
   limit). Without Telegram settings, `StdoutPublisher` prints items instead.

`siftline.pipeline.Pipeline` wires these together. A source that fails to
fetch or parse is logged and skipped; items that fail to publish are not
marked seen, so they are retried on the next cycle.

Each collector is wrapped in a `RateLimitedCollector`. After a failure the
source is skipped for a backoff period instead of being fetched again on the
next cycle; HTTP 429/503 responses honor a `Retry-After` header when the
server sends one. `SIFTLINE_SOURCE_MIN_INTERVAL` additionally spaces out
fetches of a healthy source, which helps with platforms that throttle
unauthenticated clients such as Reddit. A source that is waiting contributes
no items for that cycle and is not counted as failed.

## Usage

```
SIFTLINE_RSS_FEEDS=https://hnrss.org/frontpage siftline once
# or straight from the Hacker News API:
SIFTLINE_HN_FEED=top SIFTLINE_HN_MIN_SCORE=100 siftline once
SIFTLINE_REDDIT_SUBREDDITS=MachineLearning,LocalLLaMA SIFTLINE_REDDIT_MIN_SCORE=50 siftline once
SIFTLINE_X_BEARER_TOKEN=... SIFTLINE_X_USERNAMES=karpathy,OpenAI SIFTLINE_X_MIN_LIKES=25 siftline once
```

`siftline once` runs a single collect → dedupe → score → publish cycle and
exits (non-zero only if every source failed). Set `SIFTLINE_DB_PATH` to keep
dedupe state between runs.

```
SIFTLINE_RSS_FEEDS=https://hnrss.org/frontpage SIFTLINE_DB_PATH=seen.db siftline run
```

`siftline run` repeats the cycle every `SIFTLINE_POLL_INTERVAL` seconds
(measured start to start) until Ctrl-C or SIGTERM; the current cycle finishes
first, and a second signal stops immediately. A cycle that raises is logged
and the loop keeps going. With `SIFTLINE_SEEN_TTL_DAYS` set, seen entries
older than that are pruned after each cycle. `--cycles N` exits after N cycles.

To check how well the configured scorer separates important items from noise,
run it over a labelled evaluation set (a JSON list of items with an
`important` flag; see `tests/fixtures/eval_items.json`):

```
SIFTLINE_SCORER=heuristic SIFTLINE_SCORE_KEYWORDS=outage,vulnerability siftline eval tests/fixtures/eval_items.json
```

`siftline eval` prints precision, recall, F1, accuracy and ROC AUC at
`SIFTLINE_IMPORTANCE_THRESHOLD` (or `--threshold`), followed by the items it
missed or wrongly let through. It needs no sources and publishes nothing,
which makes it a quick way to compare prompts, models, keywords and
thresholds. With `SIFTLINE_SCORER=llm` it calls the real LLM endpoint.

Logs go to stderr as text by default; `SIFTLINE_LOG_FORMAT=json` writes one
JSON object per line with fields such as `source`, `published` and
`failed_sources`. `-v` enables debug logging.

## Configuration

Environment variables (see `siftline/config.py`):

| Variable | Meaning | Default |
| --- | --- | --- |
| `SIFTLINE_RSS_FEEDS` | comma-separated feed URLs | none |
| `SIFTLINE_HN_FEED` | Hacker News list to follow: `top`, `new` or `best` (unset = off) | none |
| `SIFTLINE_HN_LIMIT` | stories fetched per cycle from that list | 30 |
| `SIFTLINE_HN_MIN_SCORE` | skip HN stories below this point score | 0 |
| `SIFTLINE_REDDIT_SUBREDDITS` | comma-separated public subreddits (optional `r/` prefix) | none |
| `SIFTLINE_REDDIT_SORT` | Reddit listing sort: `hot`, `new`, `top`, or `rising` | `hot` |
| `SIFTLINE_REDDIT_LIMIT` | posts fetched per subreddit per cycle (1–100) | 25 |
| `SIFTLINE_REDDIT_MIN_SCORE` | skip Reddit posts below this score | 0 |
| `SIFTLINE_X_BEARER_TOKEN` | X API v2 Bearer token (unset = X collector skipped) | none |
| `SIFTLINE_X_QUERIES` | comma-separated X recent-search queries | none |
| `SIFTLINE_X_USERNAMES` | comma-separated X handles to follow (optional `@` prefix) | none |
| `SIFTLINE_X_LIMIT` | posts fetched per X query/account per cycle (10–100) | 20 |
| `SIFTLINE_X_MIN_LIKES` | skip X posts below this like count | 0 |
| `SIFTLINE_SOURCE_MIN_INTERVAL` | minimum seconds between fetches of the same source (0 = every cycle) | 0 |
| `SIFTLINE_SOURCE_BACKOFF_BASE` | seconds a source waits after a failure, doubling on consecutive failures (0 = off) | 60 |
| `SIFTLINE_SOURCE_MAX_BACKOFF` | cap on failure backoff and on a `Retry-After` wait | 3600 |
| `SIFTLINE_POLL_INTERVAL` | seconds between polls | 300 |
| `SIFTLINE_IMPORTANCE_THRESHOLD` | 0–1 cutoff for publishing | 0.7 |
| `SIFTLINE_TELEGRAM_BOT_TOKEN` | Telegram bot token from @BotFather (set with the channel id, or items go to stdout) | none |
| `SIFTLINE_TELEGRAM_CHANNEL_ID` | target channel: `@mychannel` or a numeric id like `-1001234567890`; the bot must be a channel admin | none |
| `SIFTLINE_DB_PATH` | SQLite file for seen items (in-memory if unset) | none |
| `SIFTLINE_SEEN_TTL_DAYS` | prune seen items older than this in `siftline run` | never |
| `SIFTLINE_LOG_FORMAT` | `text` or `json` | `text` |
| `SIFTLINE_SCORER` | scorer to use: `passthrough`, `heuristic` or `llm` | `passthrough` |
| `SIFTLINE_LLM_API_KEY` | API key for the LLM scorer (falls back to `heuristic` when unset) | none |
| `SIFTLINE_LLM_MODEL` | model name sent to the chat-completions API | `default` |
| `SIFTLINE_LLM_BASE_URL` | OpenAI-compatible API base URL (`/chat/completions` is appended) | `https://api.openai.com/v1` |
| `SIFTLINE_LLM_BATCH_SIZE` | items scored per LLM request (1–50) | 10 |
| `SIFTLINE_LLM_MAX_RETRIES` | retries per batch for timeouts, 429/5xx and unparseable replies | 2 |
| `SIFTLINE_LLM_TIMEOUT` | seconds per LLM request | 30 |
| `SIFTLINE_SCORE_KEYWORDS` | comma-separated keywords/topics that raise the heuristic score | none |

## Development

```
pip install -e ".[dev]"
pytest
```

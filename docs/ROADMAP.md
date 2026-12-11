# Roadmap

Future work is done in small steps; tick items off as they land.

## Phase 0 – Foundation
- [x] Project layout, `pyproject.toml`, tests
- [x] Config module (env-based)
- [x] `NewsItem` model with dedupe fingerprint
- [x] `Collector` interface + RSS/Atom collector

## Phase 1 – Pipeline core
- [x] In-memory + SQLite seen-item store (dedupe)
- [x] URL normalization for fingerprints (tracking params, `www.`, trailing slash)
- [x] Pipeline runner: collect → dedupe → score → publish (per-source error isolation)
- [x] `Scorer` / `Publisher` interfaces with pass-through and stdout stand-ins
- [x] CLI entrypoint: `siftline once`
- [ ] CLI entrypoint: `siftline run` (poll loop)
- [ ] Structured logging

## Phase 2 – More platforms
- [ ] Hacker News collector
- [ ] Reddit collector
- [ ] X / Twitter collector
- [ ] Per-source rate limiting and error isolation

## Phase 3 – LLM importance scoring
- [ ] `Scorer` interface + prompt design (score 0–1, reason, short summary)
- [ ] LLM-backed scorer with retries and batching
- [ ] Heuristic fallback scorer when LLM is unavailable
- [ ] Evaluation set + tests with a fake LLM

## Phase 4 – Telegram
- [ ] Telegram publisher (Bot API `sendMessage` to channel)
- [ ] Message formatting (title, summary, link, source)
- [ ] Rate limiting / flood control handling
- [ ] Optional bot commands (`/start`, `/topics`)

## Phase 5 – Operations
- [ ] Dockerfile and deployment docs
- [ ] CI (lint + tests)
- [ ] Metrics and health checks

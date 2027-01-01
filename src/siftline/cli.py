"""Command-line entrypoint.

``siftline once`` runs a single polling cycle; ``siftline run`` keeps polling
every ``SIFTLINE_POLL_INTERVAL`` seconds until Ctrl-C or SIGTERM;
``siftline eval FILE`` scores a labelled evaluation set with the configured
scorer and prints precision/recall/AUC without collecting or publishing.
"""
from __future__ import annotations

import argparse
import logging
import signal
import sys
import threading
from typing import Mapping, Optional, Sequence

from .collectors import (
    Collector,
    HackerNewsCollector,
    RateLimitedCollector,
    RedditCollector,
    RssCollector,
    XCollector,
)
from .collectors.x import username_query
from .config import Config
from .logs import configure_logging
from .pipeline import Pipeline
from .publish import Publisher, StdoutPublisher, TelegramPublisher
from .runner import PollLoop
from .scoring import (
    HeuristicScorer,
    LLMScorer,
    LLMScoringError,
    PassThroughScorer,
    Scorer,
    evaluate,
    load_eval_set,
)
from .store import open_store

log = logging.getLogger("siftline")

_DAY = 86400


def build_collectors(cfg: Config) -> list[Collector]:
    collectors: list[Collector] = [RssCollector(url) for url in cfg.rss_feeds]
    if cfg.hn_feed:
        collectors.append(HackerNewsCollector(feed=cfg.hn_feed, limit=cfg.hn_limit, min_score=cfg.hn_min_score))
    for sub in cfg.reddit_subreddits:
        collectors.append(
            RedditCollector(
                subreddit=sub,
                sort=cfg.reddit_sort,
                limit=cfg.reddit_limit,
                min_score=cfg.reddit_min_score,
            )
        )
    if cfg.x_enabled:
        for username in cfg.x_usernames:
            collectors.append(
                XCollector(
                    query=username_query(username),
                    bearer_token=cfg.x_bearer_token,
                    limit=cfg.x_limit,
                    min_likes=cfg.x_min_likes,
                    label=f"@{username}",
                )
            )
        for query in cfg.x_queries:
            collectors.append(
                XCollector(
                    query=query,
                    bearer_token=cfg.x_bearer_token,
                    limit=cfg.x_limit,
                    min_likes=cfg.x_min_likes,
                )
            )
    elif cfg.x_queries or cfg.x_usernames:
        log.info("skipping X collector: SIFTLINE_X_BEARER_TOKEN is not set")
    if cfg.source_min_interval or cfg.source_backoff_base:
        collectors = [
            RateLimitedCollector(
                col,
                min_interval=cfg.source_min_interval,
                backoff_base=cfg.source_backoff_base,
                max_backoff=cfg.source_max_backoff,
            )
            for col in collectors
        ]
    return collectors


def build_scorer(cfg: Config) -> Scorer:
    # "llm" asks the model and falls back to the heuristic scorer per batch
    # (or entirely when no API key is set); "heuristic" scores by keywords and
    # engagement; "passthrough" lets everything through.
    if cfg.scorer == "llm":
        heuristic = HeuristicScorer(keywords=cfg.score_keywords)
        if not cfg.llm_api_key:
            log.warning("SIFTLINE_SCORER=llm but SIFTLINE_LLM_API_KEY is unset; using the heuristic scorer")
            return heuristic
        return LLMScorer(
            cfg.llm_api_key,
            cfg.llm_model,
            base_url=cfg.llm_base_url,
            topics=cfg.score_keywords,
            batch_size=cfg.llm_batch_size,
            max_retries=cfg.llm_max_retries,
            timeout=cfg.llm_timeout,
            fallback=heuristic,
        )
    if cfg.scorer == "heuristic":
        return HeuristicScorer(keywords=cfg.score_keywords)
    return PassThroughScorer()


def build_publisher(cfg: Config) -> Publisher:
    # post to the Telegram channel when configured; otherwise print, which
    # keeps dry runs and local testing free of any Telegram setup
    if cfg.telegram_enabled:
        return TelegramPublisher(cfg.telegram_bot_token, cfg.telegram_channel_id)
    log.info("Telegram not configured; printing items to stdout")
    return StdoutPublisher()


def build_pipeline(cfg: Config) -> Pipeline:
    return Pipeline(
        collectors=build_collectors(cfg),
        store=open_store(cfg.db_path),
        scorer=build_scorer(cfg),
        publisher=build_publisher(cfg),
        threshold=cfg.importance_threshold,
    )


def _once(pipeline: Pipeline) -> int:
    stats = pipeline.run_once()
    log.info("cycle done", extra=stats.as_fields())
    # non-zero only when every source failed, so cron/systemd can alert on it
    return 1 if len(stats.failed_sources) == len(pipeline.collectors) else 0


def _run(pipeline: Pipeline, cfg: Config, max_cycles: Optional[int]) -> int:
    loop = PollLoop(
        pipeline,
        interval=cfg.poll_interval_seconds,
        prune_after=cfg.seen_ttl_days * _DAY if cfg.seen_ttl_days else None,
    )

    def _handle(signum, _frame):
        if loop.stopped:  # second signal: don't wait for a slow cycle
            raise KeyboardInterrupt
        log.info("received %s, stopping after the current cycle", signal.Signals(signum).name)
        loop.stop()

    previous = {}
    if threading.current_thread() is threading.main_thread():
        for sig in (signal.SIGINT, signal.SIGTERM):
            previous[sig] = signal.signal(sig, _handle)
    try:
        loop.run(max_cycles=max_cycles)
    except KeyboardInterrupt:  # second Ctrl-C/SIGTERM, or no handler installed
        log.info("interrupted")
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
    return 0


def _eval(parser: argparse.ArgumentParser, cfg: Config, path: str, threshold: Optional[float]) -> int:
    threshold = cfg.importance_threshold if threshold is None else threshold
    if not 0.0 <= threshold <= 1.0:
        parser.error("--threshold must be between 0 and 1")
    try:
        labelled = load_eval_set(path)
    except OSError as exc:
        parser.error(f"cannot read eval set: {exc}")
    except ValueError as exc:  # includes JSONDecodeError
        parser.error(f"bad eval set: {exc}")
    scorer = build_scorer(cfg)
    if isinstance(scorer, LLMScorer):
        # a silent per-batch fallback would report heuristic metrics under the
        # LLM's name, so evaluation fails loudly instead of mixing scorers
        scorer.fallback = None
    print(f"scorer: {scorer!r}" if isinstance(scorer, LLMScorer) else f"scorer: {type(scorer).__name__}")
    try:
        report = evaluate(scorer, labelled, threshold)
    except LLMScoringError as exc:
        print(f"evaluation aborted: {exc}", file=sys.stderr)
        return 1
    print(report.format())
    return 0


def main(argv: Optional[Sequence[str]] = None, env: Optional[Mapping[str, str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="siftline")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("once", help="run one collect/score/publish cycle and exit")
    run = sub.add_parser("run", help="poll every SIFTLINE_POLL_INTERVAL seconds until stopped")
    run.add_argument("--cycles", type=int, metavar="N", help="exit after N cycles")
    ev = sub.add_parser("eval", help="score a labelled JSON evaluation set and print metrics")
    ev.add_argument("file", help="JSON list of items with an 'important' label")
    ev.add_argument("--threshold", type=float, metavar="T",
                    help="importance cutoff (default: SIFTLINE_IMPORTANCE_THRESHOLD)")
    args = parser.parse_args(argv)

    try:
        cfg = Config.from_env(env)
    except ValueError as exc:
        parser.error(f"bad configuration: {exc}")
    configure_logging(cfg.log_format, verbose=args.verbose)
    if args.command == "eval":
        return _eval(parser, cfg, args.file, args.threshold)
    if not cfg.has_sources:
        parser.error("no sources configured; set SIFTLINE_RSS_FEEDS, SIFTLINE_HN_FEED, SIFTLINE_REDDIT_SUBREDDITS, or SIFTLINE_X_BEARER_TOKEN + SIFTLINE_X_QUERIES/SIFTLINE_X_USERNAMES")
    if args.command == "run" and args.cycles is not None and args.cycles < 1:
        parser.error("--cycles must be at least 1")

    pipeline = build_pipeline(cfg)
    try:
        if args.command == "once":
            return _once(pipeline)
        return _run(pipeline, cfg, args.cycles)
    finally:
        pipeline.store.close()


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

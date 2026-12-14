"""Command-line entrypoint: ``siftline once`` runs a single polling cycle."""
from __future__ import annotations

import argparse
import logging
from typing import Mapping, Optional, Sequence

from .collectors import RssCollector
from .config import Config
from .logs import configure_logging
from .pipeline import Pipeline
from .publish import StdoutPublisher
from .scoring import PassThroughScorer
from .store import open_store

log = logging.getLogger("siftline")


def build_pipeline(cfg: Config) -> Pipeline:
    # Scoring and Telegram publishing are stand-ins until Phases 3 and 4.
    return Pipeline(
        collectors=[RssCollector(url) for url in cfg.rss_feeds],
        store=open_store(cfg.db_path),
        scorer=PassThroughScorer(),
        publisher=StdoutPublisher(),
        threshold=cfg.importance_threshold,
    )


def main(argv: Optional[Sequence[str]] = None, env: Optional[Mapping[str, str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="siftline")
    parser.add_argument("-v", "--verbose", action="store_true", help="debug logging")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("once", help="run one collect/score/publish cycle and exit")
    args = parser.parse_args(argv)

    try:
        cfg = Config.from_env(env)
    except ValueError as exc:
        parser.error(f"bad configuration: {exc}")
    configure_logging(cfg.log_format, verbose=args.verbose)
    if not cfg.rss_feeds:
        parser.error("no sources configured; set SIFTLINE_RSS_FEEDS")

    pipeline = build_pipeline(cfg)
    try:
        stats = pipeline.run_once()
    finally:
        pipeline.store.close()
    log.info("cycle done", extra=stats.as_fields())
    # non-zero only when every source failed, so cron/systemd can alert on it
    return 1 if len(stats.failed_sources) == len(pipeline.collectors) else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

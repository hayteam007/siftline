"""Command-line entrypoint: ``siftline once`` runs a single polling cycle."""
from __future__ import annotations

import argparse
import logging
from typing import Mapping, Optional, Sequence

from .collectors import RssCollector
from .config import Config
from .pipeline import Pipeline
from .publish import StdoutPublisher
from .scoring import PassThroughScorer
from .store import open_store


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

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    cfg = Config.from_env(env)
    if not cfg.rss_feeds:
        parser.error("no sources configured; set SIFTLINE_RSS_FEEDS")

    pipeline = build_pipeline(cfg)
    try:
        stats = pipeline.run_once()
    finally:
        pipeline.store.close()
    logging.getLogger("siftline").info(
        "collected=%d new=%d published=%d skipped=%d failed_sources=%d failed_publishes=%d",
        stats.collected, stats.new, stats.published, stats.skipped,
        len(stats.failed_sources), stats.failed_publishes,
    )
    # non-zero only when every source failed, so cron/systemd can alert on it
    return 1 if len(stats.failed_sources) == len(pipeline.collectors) else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

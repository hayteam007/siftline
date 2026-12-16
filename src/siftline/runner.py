"""Poll loop for ``siftline run``: call ``Pipeline.run_once`` on a fixed cadence."""
from __future__ import annotations

import logging
import threading
import time
from typing import Callable, Optional

from .pipeline import Pipeline

log = logging.getLogger(__name__)


class PollLoop:
    """Runs pipeline cycles every ``interval`` seconds until stopped.

    * The interval is measured start-to-start, so a slow cycle does not push
      the schedule back; an overrunning cycle is followed immediately by the
      next one.
    * An exception inside a cycle is logged and the loop carries on; nothing
      from that cycle is marked seen, so its items are retried.
    * If ``prune_after`` is set, seen-store entries older than that many
      seconds are dropped after each cycle.
    * ``sleep`` and ``clock`` are injectable for tests. The default sleep waits
      on an event so ``stop()`` (e.g. from a signal handler) returns promptly.
    """

    def __init__(
        self,
        pipeline: Pipeline,
        interval: float,
        *,
        prune_after: Optional[float] = None,
        sleep: Optional[Callable[[float], None]] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if interval <= 0:
            raise ValueError("interval must be positive")
        self.pipeline = pipeline
        self.interval = interval
        self.prune_after = prune_after
        self._stop = threading.Event()
        self._sleep = sleep or self._wait
        self._clock = clock
        self.cycles = 0
        self.failed_cycles = 0

    def _wait(self, seconds: float) -> None:
        self._stop.wait(seconds)

    def stop(self) -> None:
        self._stop.set()

    @property
    def stopped(self) -> bool:
        return self._stop.is_set()

    def run_cycle(self) -> None:
        self.cycles += 1
        try:
            stats = self.pipeline.run_once()
        except Exception:
            self.failed_cycles += 1
            log.exception("cycle %d failed", self.cycles, extra={"cycle": self.cycles})
            return
        log.info("cycle done", extra={"cycle": self.cycles, **stats.as_fields()})
        if self.prune_after:
            try:
                removed = self.pipeline.store.prune(self.prune_after)
            except Exception:
                log.exception("pruning seen store failed")
            else:
                if removed:
                    log.info("pruned seen store", extra={"removed": removed})

    def run(self, max_cycles: Optional[int] = None) -> int:
        """Loop until ``stop()`` or ``max_cycles``; returns cycles run."""
        log.info("poll loop started", extra={"interval": self.interval})
        start = self.cycles
        while not self.stopped:
            began = self._clock()
            self.run_cycle()
            if max_cycles is not None and self.cycles - start >= max_cycles:
                break
            if self.stopped:
                break
            elapsed = self._clock() - began
            remaining = self.interval - elapsed
            if remaining > 0:
                self._sleep(remaining)
            else:
                log.warning("cycle overran interval", extra={"elapsed": round(elapsed, 3), "interval": self.interval})
        log.info("poll loop stopped", extra={"cycles": self.cycles - start})
        return self.cycles - start

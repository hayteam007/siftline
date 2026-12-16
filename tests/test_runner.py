import threading

import pytest

from siftline.collectors import Collector
from siftline.models import NewsItem
from siftline.pipeline import Pipeline, RunStats
from siftline.publish import MemoryPublisher
from siftline.runner import PollLoop
from siftline.scoring import PassThroughScorer
from siftline.store import MemorySeenStore, SqliteSeenStore


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class Feed(Collector):
    name = "feed"

    def __init__(self):
        self.batches = []

    def collect(self):
        return self.batches.pop(0) if self.batches else []


def _item(n):
    return NewsItem(source="t", title=f"Story {n}", url=f"https://e.com/{n}")


def _pipeline(collector, store=None, publisher=None):
    return Pipeline([collector], store or MemorySeenStore(), PassThroughScorer(),
                    publisher or MemoryPublisher(), threshold=0.5)


def test_runs_cycles_and_sleeps_the_remaining_interval():
    clock, sleeps = FakeClock(), []
    feed = Feed()
    feed.batches = [[_item(1)], [_item(1), _item(2)], [_item(3)]]
    pub = MemoryPublisher()
    pipe = _pipeline(feed, publisher=pub)

    def slow_run_once(orig=pipe.run_once):
        clock.now += 2  # each cycle takes 2s of "wall" time
        return orig()

    pipe.run_once = slow_run_once
    loop = PollLoop(pipe, interval=60, sleep=sleeps.append, clock=clock)
    assert loop.run(max_cycles=3) == 3
    assert [s.item.title for s in pub.published] == ["Story 1", "Story 2", "Story 3"]
    assert sleeps == [58, 58]  # no sleep after the last cycle


def test_overrunning_cycle_starts_next_immediately():
    clock, sleeps = FakeClock(), []
    pipe = _pipeline(Feed())

    def very_slow(orig=pipe.run_once):
        clock.now += 90
        return orig()

    pipe.run_once = very_slow
    PollLoop(pipe, interval=60, sleep=sleeps.append, clock=clock).run(max_cycles=2)
    assert sleeps == []


def test_cycle_exception_is_logged_and_loop_continues(caplog):
    pipe = _pipeline(Feed())
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("scorer timed out")
        return RunStats()

    pipe.run_once = flaky
    loop = PollLoop(pipe, interval=1, sleep=lambda s: None)
    assert loop.run(max_cycles=3) == 3
    assert loop.failed_cycles == 1
    assert "cycle 1 failed" in caplog.text


def test_stop_from_sleep_ends_loop():
    pipe = _pipeline(Feed())
    loop = PollLoop(pipe, interval=5, sleep=lambda s: loop.stop())
    assert loop.run() == 1
    assert loop.stopped


def test_stop_interrupts_default_sleep_promptly():
    loop = PollLoop(_pipeline(Feed()), interval=3600)
    t = threading.Thread(target=loop.run)
    t.start()
    loop.stop()
    t.join(timeout=2)
    assert not t.is_alive()


def test_prunes_old_seen_entries_after_each_cycle():
    now = [0.0]
    store = SqliteSeenStore(clock=lambda: now[0])
    store.add_many(["old"])
    now[0] = 10_000.0
    store.add_many(["fresh"])
    loop = PollLoop(_pipeline(Feed(), store=store), interval=1,
                    prune_after=3600, sleep=lambda s: None)
    loop.run(max_cycles=1)
    assert not store.has("old")
    assert store.has("fresh")


def test_memory_store_prune_is_a_noop():
    store = MemorySeenStore()
    store.add("a")
    assert store.prune(0) == 0
    assert store.has("a")


def test_rejects_non_positive_interval():
    with pytest.raises(ValueError):
        PollLoop(_pipeline(Feed()), interval=0)

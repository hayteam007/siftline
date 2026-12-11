import pytest

from siftline.models import NewsItem
from siftline.store import MemorySeenStore, SqliteSeenStore, open_store


def _item(url, title="t"):
    return NewsItem(source="rss", title=title, url=url)


@pytest.fixture(params=["memory", "sqlite"])
def store(request):
    s = MemorySeenStore() if request.param == "memory" else SqliteSeenStore()
    yield s
    s.close()


def test_add_and_has(store):
    assert not store.has("abc")
    store.add("abc")
    store.add("abc")
    assert store.has("abc")
    assert len(store) == 1


def test_filter_new_drops_seen_and_in_batch_duplicates(store):
    a, b = _item("https://e.com/a"), _item("https://e.com/b")
    store.add(a.fingerprint)
    dup = _item("https://www.e.com/b/?utm_source=x")
    assert store.filter_new([a, b, dup]) == [b]
    # filter_new must not mark anything as seen
    assert not store.has(b.fingerprint)


def test_sqlite_persists_across_reopen(tmp_path):
    path = str(tmp_path / "seen.db")
    s = SqliteSeenStore(path)
    s.add_many(["x", "y"])
    s.close()
    s2 = SqliteSeenStore(path)
    assert s2.has("x") and s2.has("y") and len(s2) == 2
    s2.close()


def test_sqlite_prune():
    now = [1000.0]
    s = SqliteSeenStore(clock=lambda: now[0])
    s.add("old")
    now[0] = 5000.0
    s.add("new")
    assert s.prune(older_than_seconds=1000) == 1
    assert not s.has("old") and s.has("new")


def test_open_store(tmp_path):
    assert isinstance(open_store(None), MemorySeenStore)
    s = open_store(str(tmp_path / "db.sqlite"))
    assert isinstance(s, SqliteSeenStore)
    s.close()

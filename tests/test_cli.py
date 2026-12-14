import pytest

from siftline import cli
from siftline.collectors import rss

FEED = """<?xml version="1.0"?>
<rss version="2.0"><channel>
<item><title>Big event</title><link>https://x.example/1</link></item>
</channel></rss>"""


def _fake_fetch(monkeypatch, fetch):
    monkeypatch.setattr(cli, "RssCollector", lambda url: rss.RssCollector(url, fetch=fetch))


def test_once_publishes_then_dedupes_with_sqlite(tmp_path, monkeypatch, capsys):
    _fake_fetch(monkeypatch, lambda url: FEED)
    env = {"SIFTLINE_RSS_FEEDS": "https://x.example/feed", "SIFTLINE_DB_PATH": str(tmp_path / "s.db")}
    assert cli.main(["once"], env=env) == 0
    assert "Big event — https://x.example/1" in capsys.readouterr().out
    assert cli.main(["once"], env=env) == 0
    assert "Big event" not in capsys.readouterr().out


def test_once_fails_when_every_source_fails(monkeypatch):
    def boom(url):
        raise OSError("down")

    _fake_fetch(monkeypatch, boom)
    assert cli.main(["once"], env={"SIFTLINE_RSS_FEEDS": "https://x.example/feed"}) == 1


def test_once_requires_a_source():
    with pytest.raises(SystemExit) as exc:
        cli.main(["once"], env={})
    assert exc.value.code == 2

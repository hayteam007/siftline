from siftline.collectors import Collector, RssCollector, parse_feed

RSS = """<?xml version="1.0"?>
<rss version="2.0"><channel><title>t</title>
<item><title>Big event</title><link>https://x.example/1</link>
<description>Details</description><pubDate>Mon, 08 Dec 2026 10:00:00 GMT</pubDate></item>
<item><title></title><link>https://x.example/skip</link></item>
</channel></rss>"""

ATOM = """<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom">
<entry><title>Atom item</title><link href="https://y.example/a"/>
<summary>S</summary><updated>2026-12-08T10:00:00Z</updated></entry></feed>"""


def test_parse_rss_skips_incomplete_items():
    items = parse_feed(RSS, "rss:test")
    assert len(items) == 1
    assert items[0].title == "Big event"
    assert items[0].published_at.year == 2026


def test_parse_atom():
    items = parse_feed(ATOM, "rss:test")
    assert [i.url for i in items] == ["https://y.example/a"]
    assert items[0].published_at is not None


def test_rss_collector_uses_injected_fetch():
    c = RssCollector("https://x.example/feed", fetch=lambda url: RSS)
    assert isinstance(c, Collector)
    assert c.collect()[0].source == "rss:https://x.example/feed"


def test_fingerprint_stable():
    a, b = parse_feed(RSS, "s1")[0], parse_feed(RSS, "s2")[0]
    assert a.fingerprint == b.fingerprint

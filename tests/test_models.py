from siftline.models import NewsItem, normalize_url


def test_normalize_strips_tracking_and_trailing_slash():
    assert (
        normalize_url("https://WWW.Example.com/story/?utm_source=x&id=5&fbclid=abc#top")
        == "https://example.com/story?id=5"
    )


def test_normalize_sorts_query_and_upgrades_http():
    assert normalize_url("http://example.com/a?b=2&a=1") == "https://example.com/a?a=1&b=2"


def test_normalize_empty():
    assert normalize_url("") == ""


def test_fingerprint_ignores_tracking_params():
    a = NewsItem(source="rss", title="T", url="https://example.com/x?utm_medium=feed")
    b = NewsItem(source="hn", title="T (HN)", url="https://www.example.com/x/")
    assert a.fingerprint == b.fingerprint


def test_fingerprint_falls_back_to_title():
    a = NewsItem(source="x", title="  Same Title ", url="")
    b = NewsItem(source="y", title="same title", url="")
    assert a.fingerprint == b.fingerprint

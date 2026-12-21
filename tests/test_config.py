import pytest

from siftline.config import Config


def test_from_env_defaults():
    cfg = Config.from_env({})
    assert cfg.rss_feeds == []
    assert cfg.poll_interval_seconds == 300
    assert cfg.importance_threshold == 0.7
    assert cfg.db_path is None


def test_from_env_parses_values():
    cfg = Config.from_env(
        {
            "SIFTLINE_RSS_FEEDS": "https://a.example/feed, https://b.example/rss",
            "SIFTLINE_POLL_INTERVAL": "60",
            "SIFTLINE_IMPORTANCE_THRESHOLD": "0.5",
            "SIFTLINE_TELEGRAM_CHANNEL_ID": "@news",
        }
    )
    assert cfg.rss_feeds == ["https://a.example/feed", "https://b.example/rss"]
    assert cfg.poll_interval_seconds == 60
    assert cfg.importance_threshold == 0.5
    assert cfg.telegram_channel_id == "@news"


def test_invalid_threshold_rejected():
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_IMPORTANCE_THRESHOLD": "1.5"})


def test_db_path_from_env():
    assert Config.from_env({"SIFTLINE_DB_PATH": "/var/lib/siftline/seen.db"}).db_path == "/var/lib/siftline/seen.db"


def test_seen_ttl_days():
    assert Config.from_env({}).seen_ttl_days is None
    assert Config.from_env({"SIFTLINE_SEEN_TTL_DAYS": "14"}).seen_ttl_days == 14.0
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_SEEN_TTL_DAYS": "0"})


def test_hacker_news_settings():
    cfg = Config.from_env({"SIFTLINE_HN_FEED": " Best ", "SIFTLINE_HN_LIMIT": "10", "SIFTLINE_HN_MIN_SCORE": "50"})
    assert (cfg.hn_feed, cfg.hn_limit, cfg.hn_min_score) == ("best", 10, 50)
    assert cfg.has_sources
    assert not Config.from_env({}).has_sources


def test_bad_hacker_news_feed_rejected():
    import pytest
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_HN_FEED": "worst"})
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_HN_FEED": "top", "SIFTLINE_HN_LIMIT": "0"})


def test_reddit_settings():
    cfg = Config.from_env(
        {
            "SIFTLINE_REDDIT_SUBREDDITS": "r/MachineLearning, LocalLLaMA",
            "SIFTLINE_REDDIT_SORT": " New ",
            "SIFTLINE_REDDIT_LIMIT": "15",
            "SIFTLINE_REDDIT_MIN_SCORE": "25",
        }
    )
    assert cfg.reddit_subreddits == ["MachineLearning", "LocalLLaMA"]
    assert (cfg.reddit_sort, cfg.reddit_limit, cfg.reddit_min_score) == ("new", 15, 25)
    assert cfg.has_sources


def test_bad_reddit_settings_rejected():
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_REDDIT_SUBREDDITS": "bad/sub"})
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_REDDIT_SUBREDDITS": "python", "SIFTLINE_REDDIT_SORT": "best"})
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_REDDIT_SUBREDDITS": "python", "SIFTLINE_REDDIT_LIMIT": "150"})


def test_rate_limit_settings():
    cfg = Config.from_env({})
    assert (cfg.source_min_interval, cfg.source_backoff_base, cfg.source_max_backoff) == (0, 60, 3600)
    cfg = Config.from_env(
        {
            "SIFTLINE_SOURCE_MIN_INTERVAL": "90",
            "SIFTLINE_SOURCE_BACKOFF_BASE": "15",
            "SIFTLINE_SOURCE_MAX_BACKOFF": "600",
        }
    )
    assert (cfg.source_min_interval, cfg.source_backoff_base, cfg.source_max_backoff) == (90, 15, 600)
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_SOURCE_BACKOFF_BASE": "-1"})

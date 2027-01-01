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
            "SIFTLINE_TELEGRAM_BOT_TOKEN": "1:abc",
            "SIFTLINE_TELEGRAM_CHANNEL_ID": "@news",
        }
    )
    assert cfg.rss_feeds == ["https://a.example/feed", "https://b.example/rss"]
    assert cfg.poll_interval_seconds == 60
    assert cfg.importance_threshold == 0.5
    assert cfg.telegram_channel_id == "@news"
    assert cfg.telegram_enabled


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


def test_x_settings_and_graceful_skip_without_token():
    cfg_no_token = Config.from_env({"SIFTLINE_X_QUERIES": "llm news", "SIFTLINE_X_USERNAMES": "@karpathy"})
    assert cfg_no_token.x_bearer_token is None
    assert cfg_no_token.x_queries == ["llm news"]
    assert cfg_no_token.x_usernames == ["karpathy"]
    assert not cfg_no_token.x_enabled
    assert not cfg_no_token.has_sources

    cfg_no_queries = Config.from_env({"SIFTLINE_X_BEARER_TOKEN": "tok"})
    assert not cfg_no_queries.x_enabled
    assert not cfg_no_queries.has_sources

    cfg = Config.from_env(
        {
            "SIFTLINE_X_BEARER_TOKEN": " tok123 ",
            "SIFTLINE_X_QUERIES": "ai safety, local llm",
            "SIFTLINE_X_USERNAMES": "@karpathy, OpenAI",
            "SIFTLINE_X_LIMIT": "30",
            "SIFTLINE_X_MIN_LIKES": "15",
        }
    )
    assert cfg.x_bearer_token == "tok123"
    assert cfg.x_queries == ["ai safety", "local llm"]
    assert cfg.x_usernames == ["karpathy", "OpenAI"]
    assert (cfg.x_limit, cfg.x_min_likes) == (30, 15)
    assert cfg.x_enabled and cfg.has_sources


def test_bad_x_settings_rejected():
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_X_USERNAMES": "bad handle"})
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_X_LIMIT": "5"})
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_X_LIMIT": "101"})
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_X_MIN_LIKES": "-1"})


def test_llm_settings_from_env():
    cfg = Config.from_env({
        "SIFTLINE_SCORER": "LLM",
        "SIFTLINE_LLM_API_KEY": " sk-x ",
        "SIFTLINE_LLM_MODEL": "gpt-test",
        "SIFTLINE_LLM_BASE_URL": "http://localhost:8000/v1",
        "SIFTLINE_LLM_BATCH_SIZE": "5",
        "SIFTLINE_LLM_MAX_RETRIES": "0",
        "SIFTLINE_LLM_TIMEOUT": "12.5",
    })
    assert cfg.scorer == "llm"
    assert (cfg.llm_api_key, cfg.llm_model, cfg.llm_base_url) == ("sk-x", "gpt-test", "http://localhost:8000/v1")
    assert (cfg.llm_batch_size, cfg.llm_max_retries, cfg.llm_timeout) == (5, 0, 12.5)


def test_llm_defaults():
    cfg = Config.from_env({"SIFTLINE_LLM_API_KEY": "  "})
    assert cfg.llm_api_key is None
    assert cfg.llm_base_url == "https://api.openai.com/v1"
    assert (cfg.llm_batch_size, cfg.llm_max_retries, cfg.llm_timeout) == (10, 2, 30.0)


@pytest.mark.parametrize("env", [
    {"SIFTLINE_LLM_BATCH_SIZE": "0"},
    {"SIFTLINE_LLM_BATCH_SIZE": "51"},
    {"SIFTLINE_LLM_MAX_RETRIES": "-1"},
    {"SIFTLINE_LLM_TIMEOUT": "0"},
    {"SIFTLINE_LLM_TIMEOUT": "nan"},
    {"SIFTLINE_LLM_BASE_URL": "ftp://x"},
])
def test_invalid_llm_settings_rejected(env):
    with pytest.raises(ValueError):
        Config.from_env(env)


@pytest.mark.parametrize("env", [
    {"SIFTLINE_TELEGRAM_BOT_TOKEN": "1:abc"},
    {"SIFTLINE_TELEGRAM_CHANNEL_ID": "@siftline_news"},
    {"SIFTLINE_TELEGRAM_BOT_TOKEN": "1:abc", "SIFTLINE_TELEGRAM_CHANNEL_ID": "siftline_news"},
])
def test_rejects_incomplete_or_bad_telegram_settings(env):
    with pytest.raises(ValueError):
        Config.from_env(env)


def test_telegram_enabled_needs_token_and_channel():
    assert not Config.from_env({}).telegram_enabled
    cfg = Config.from_env({"SIFTLINE_TELEGRAM_BOT_TOKEN": "1:abc", "SIFTLINE_TELEGRAM_CHANNEL_ID": "-1001234567890"})
    assert cfg.telegram_enabled

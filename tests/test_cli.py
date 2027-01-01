import pytest

from siftline import cli
from siftline.collectors import rss
from siftline.config import Config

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


def _no_sleep(monkeypatch):
    real = cli.PollLoop
    monkeypatch.setattr(cli, "PollLoop", lambda *a, **kw: real(*a, sleep=lambda s: None, **kw))


def test_run_polls_until_cycle_limit(tmp_path, monkeypatch, capsys):
    feeds = iter([FEED, FEED.replace("Big event", "Second").replace("/1<", "/2<")])
    _fake_fetch(monkeypatch, lambda url: next(feeds))
    _no_sleep(monkeypatch)
    env = {"SIFTLINE_RSS_FEEDS": "https://x.example/feed", "SIFTLINE_DB_PATH": str(tmp_path / "s.db")}
    assert cli.main(["run", "--cycles", "2"], env=env) == 0
    out = capsys.readouterr().out
    assert "Big event" in out and "Second" in out


def test_run_survives_failing_sources(monkeypatch):
    def boom(url):
        raise OSError("down")

    _fake_fetch(monkeypatch, boom)
    _no_sleep(monkeypatch)
    assert cli.main(["run", "--cycles", "2"], env={"SIFTLINE_RSS_FEEDS": "https://x.example/feed"}) == 0


def test_run_passes_interval_and_ttl(monkeypatch):
    seen = {}

    class Recorder:
        def __init__(self, pipeline, interval, prune_after=None):
            seen.update(interval=interval, prune_after=prune_after)

        def run(self, max_cycles=None):
            return 0

        def stop(self):
            pass

    monkeypatch.setattr(cli, "PollLoop", Recorder)
    env = {"SIFTLINE_RSS_FEEDS": "https://x.example/feed",
           "SIFTLINE_POLL_INTERVAL": "45", "SIFTLINE_SEEN_TTL_DAYS": "7"}
    assert cli.main(["run"], env=env) == 0
    assert seen == {"interval": 45, "prune_after": 7 * 86400}


def test_run_rejects_zero_cycles():
    with pytest.raises(SystemExit) as exc:
        cli.main(["run", "--cycles", "0"], env={"SIFTLINE_RSS_FEEDS": "https://x.example/feed"})
    assert exc.value.code == 2


def test_bad_config_is_a_usage_error():
    with pytest.raises(SystemExit) as exc:
        cli.main(["once"], env={"SIFTLINE_RSS_FEEDS": "https://x.example/feed", "SIFTLINE_POLL_INTERVAL": "0"})
    assert exc.value.code == 2


def test_build_collectors_includes_hacker_news():
    from siftline.collectors import HackerNewsCollector, RssCollector
    from siftline.config import Config
    cfg = Config.from_env({"SIFTLINE_RSS_FEEDS": "https://x.example/feed", "SIFTLINE_HN_FEED": "new", "SIFTLINE_HN_LIMIT": "5"})
    rss, hn = [getattr(c, "inner", c) for c in cli.build_collectors(cfg)]
    assert isinstance(rss, RssCollector) and isinstance(hn, HackerNewsCollector)
    assert (hn.feed, hn.limit) == ("new", 5)


def test_build_collectors_includes_reddit():
    from siftline.collectors import RedditCollector
    from siftline.config import Config

    cfg = Config.from_env(
        {
            "SIFTLINE_REDDIT_SUBREDDITS": "r/MachineLearning, LocalLLaMA",
            "SIFTLINE_REDDIT_SORT": "new",
            "SIFTLINE_REDDIT_LIMIT": "10",
            "SIFTLINE_REDDIT_MIN_SCORE": "20",
        }
    )
    collectors = [getattr(c, "inner", c) for c in cli.build_collectors(cfg)]
    assert len(collectors) == 2
    assert all(isinstance(c, RedditCollector) for c in collectors)
    assert [c.subreddit for c in collectors] == ["MachineLearning", "LocalLLaMA"]
    assert (collectors[0].sort, collectors[0].limit, collectors[0].min_score) == ("new", 10, 20)


def test_build_collectors_wraps_sources_with_rate_limiting():
    from siftline.collectors import RateLimitedCollector, RssCollector

    cfg = Config.from_env(
        {
            "SIFTLINE_RSS_FEEDS": "https://e.com/a.xml,https://e.com/b.xml",
            "SIFTLINE_SOURCE_MIN_INTERVAL": "120",
            "SIFTLINE_SOURCE_BACKOFF_BASE": "30",
            "SIFTLINE_SOURCE_MAX_BACKOFF": "900",
        }
    )
    collectors = cli.build_collectors(cfg)
    assert len(collectors) == 2
    assert all(isinstance(c, RateLimitedCollector) for c in collectors)
    assert all(isinstance(c.inner, RssCollector) for c in collectors)
    assert (collectors[0].min_interval, collectors[0].backoff_base, collectors[0].max_backoff) == (120, 30, 900)


def test_rate_limiting_can_be_disabled():
    from siftline.collectors import RateLimitedCollector

    cfg = Config.from_env(
        {
            "SIFTLINE_RSS_FEEDS": "https://e.com/a.xml",
            "SIFTLINE_SOURCE_MIN_INTERVAL": "0",
            "SIFTLINE_SOURCE_BACKOFF_BASE": "0",
        }
    )
    collectors = [getattr(c, "inner", c) for c in cli.build_collectors(cfg)]
    assert not any(isinstance(c, RateLimitedCollector) for c in collectors)


def test_build_collectors_includes_x_and_skips_when_token_unset():
    from siftline.collectors import RateLimitedCollector, RssCollector, XCollector

    # Without bearer token, X is skipped gracefully while other sources still run
    cfg_skip = Config.from_env(
        {
            "SIFTLINE_RSS_FEEDS": "https://e.com/a.xml",
            "SIFTLINE_X_QUERIES": "llm",
            "SIFTLINE_X_USERNAMES": "@karpathy",
        }
    )
    inner_skip = [getattr(c, "inner", c) for c in cli.build_collectors(cfg_skip)]
    assert len(inner_skip) == 1 and isinstance(inner_skip[0], RssCollector)

    # With bearer token, usernames and queries are wired and rate-limited
    cfg = Config.from_env(
        {
            "SIFTLINE_X_BEARER_TOKEN": "tok",
            "SIFTLINE_X_USERNAMES": "@karpathy",
            "SIFTLINE_X_QUERIES": "siftline OR llm",
            "SIFTLINE_X_LIMIT": "15",
            "SIFTLINE_X_MIN_LIKES": "10",
        }
    )
    wrapped = cli.build_collectors(cfg)
    assert len(wrapped) == 2
    assert all(isinstance(c, RateLimitedCollector) for c in wrapped)
    inner = [c.inner for c in wrapped]
    assert all(isinstance(c, XCollector) for c in inner)
    assert inner[0].name == "x:@karpathy"
    assert inner[0].query == "from:karpathy -is:retweet"
    assert inner[1].name == "x:siftline OR llm"
    assert (inner[0].limit, inner[0].min_likes) == (15, 10)


def test_build_scorer_llm_with_key_uses_llm_with_heuristic_fallback():
    from siftline.cli import build_scorer
    from siftline.scoring import HeuristicScorer, LLMScorer

    cfg = Config.from_env({"SIFTLINE_SCORER": "llm", "SIFTLINE_LLM_API_KEY": "sk-x",
                           "SIFTLINE_LLM_MODEL": "m", "SIFTLINE_LLM_BATCH_SIZE": "4",
                           "SIFTLINE_SCORE_KEYWORDS": "ai,rust"})
    scorer = build_scorer(cfg)
    assert isinstance(scorer, LLMScorer)
    assert (scorer.model, scorer.batch_size, scorer.topics) == ("m", 4, ("ai", "rust"))
    assert isinstance(scorer.fallback, HeuristicScorer)


def test_build_scorer_llm_without_key_falls_back_to_heuristic():
    from siftline.cli import build_scorer
    from siftline.scoring import HeuristicScorer

    assert isinstance(build_scorer(Config.from_env({"SIFTLINE_SCORER": "llm"})), HeuristicScorer)


EVAL_FIXTURE = str(__import__("pathlib").Path(__file__).parent / "fixtures" / "eval_items.json")


def test_eval_prints_metrics_without_sources(capsys):
    env = {"SIFTLINE_SCORER": "heuristic", "SIFTLINE_SCORE_KEYWORDS": "vulnerability,outage,kernel"}
    assert cli.main(["eval", EVAL_FIXTURE, "--threshold", "0.6"], env=env) == 0
    out = capsys.readouterr().out
    assert "scorer: HeuristicScorer" in out
    assert "items: 16  threshold: 0.6" in out
    assert "precision:" in out and "auc:" in out


def test_eval_defaults_to_configured_threshold(capsys):
    env = {"SIFTLINE_IMPORTANCE_THRESHOLD": "0.5"}
    assert cli.main(["eval", EVAL_FIXTURE], env=env) == 0
    out = capsys.readouterr().out
    assert "scorer: PassThroughScorer" in out
    assert "threshold: 0.5" in out
    assert "recall: 1.00" in out


@pytest.mark.parametrize(
    "contents, extra_args",
    [
        (None, []),  # missing file
        ("not json", []),
        ('[{"title": "x"}]', []),
        ('[{"title": "x", "important": true}]', ["--threshold", "2"]),
    ],
)
def test_eval_rejects_bad_input(tmp_path, contents, extra_args):
    path = tmp_path / "eval.json"
    if contents is not None:
        path.write_text(contents)
    with pytest.raises(SystemExit) as exc:
        cli.main(["eval", str(path), *extra_args], env={})
    assert exc.value.code == 2


def test_eval_with_llm_fails_instead_of_silently_falling_back(monkeypatch, capsys):
    from siftline.scoring import HeuristicScorer, LLMScorer
    from siftline.scoring.llm import LLMError

    def down(url, headers, body, timeout):
        raise LLMError("HTTP 401", status=401, retryable=False)

    scorer = LLMScorer("sk-test", "test-model", transport=down, fallback=HeuristicScorer())
    monkeypatch.setattr(cli, "build_scorer", lambda cfg: scorer)
    assert cli.main(["eval", EVAL_FIXTURE], env={"SIFTLINE_SCORER": "llm"}) == 1
    captured = capsys.readouterr()
    assert "evaluation aborted" in captured.err
    assert "precision:" not in captured.out


def test_build_publisher_uses_telegram_when_configured():
    from siftline.publish import StdoutPublisher, TelegramPublisher

    cfg = Config.from_env({"SIFTLINE_TELEGRAM_BOT_TOKEN": "1:abc", "SIFTLINE_TELEGRAM_CHANNEL_ID": "@siftline_news"})
    pub = cli.build_publisher(cfg)
    assert isinstance(pub, TelegramPublisher)
    assert pub.chat_id == "@siftline_news"
    assert isinstance(cli.build_publisher(Config.from_env({})), StdoutPublisher)

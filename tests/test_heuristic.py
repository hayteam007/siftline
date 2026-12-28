import math

import pytest

from siftline import cli
from siftline.config import Config
from siftline.models import NewsItem
from siftline.scoring import HeuristicScorer, PassThroughScorer, Scorer
from siftline.scoring.heuristic import BASE_SCORE, engagement_total


def _item(title="Story", summary="", **extra):
    return NewsItem(source="rss:test", title=title, url="https://e.com/a", summary=summary, extra=extra)


def test_heuristic_is_a_scorer_and_preserves_order():
    scorer = HeuristicScorer()
    assert isinstance(scorer, Scorer)
    items = [_item("A"), _item("B")]
    scored = scorer.score(items)
    assert [s.item for s in scored] == items
    assert all(s.score == BASE_SCORE for s in scored)
    assert scored[0].reason == "heuristic: no engagement data"
    assert scored[0].summary == "A"  # falls back to the title


def test_keywords_raise_score_and_match_whole_words_only():
    scorer = HeuristicScorer(keywords=["AI", "open source", "ai", " "])
    assert scorer.keywords == ["AI", "open source"]

    hit = scorer.score_item(_item("New AI model released", summary="An open source release."))
    miss = scorer.score_item(_item("He said the email arrived"))
    assert hit.score == pytest.approx(BASE_SCORE + 0.4)
    assert "matched AI, open source" in hit.reason
    assert miss.score == BASE_SCORE
    assert "no keyword match" in miss.reason


def test_keyword_in_summary_counts_and_bonus_is_capped():
    scorer = HeuristicScorer(keywords=["rust", "compiler", "llvm"])
    scored = scorer.score_item(_item("Release notes", summary="Rust compiler built on LLVM"))
    assert scored.score == pytest.approx(BASE_SCORE + 0.4)


def test_engagement_bonus_grows_logarithmically_and_saturates():
    scorer = HeuristicScorer()
    low = scorer.score_item(_item(score=10)).score
    high = scorer.score_item(_item(score=300)).score
    viral = scorer.score_item(_item(score=50000)).score
    assert BASE_SCORE < low < high < viral
    assert viral == pytest.approx(BASE_SCORE + 0.3)

    x_item = _item(likes=40, retweets=10, replies=4)
    assert engagement_total(x_item) == 40 + 20 + 6
    assert scorer.score_item(x_item).score > BASE_SCORE


def test_bad_engagement_values_are_ignored():
    assert engagement_total(_item(score=math.nan, likes=math.inf, comments="12", replies=True)) == 0
    assert engagement_total(_item(score=-50)) == 0
    assert HeuristicScorer().score_item(_item(score=math.inf)).score == BASE_SCORE


def test_combined_signals_stay_within_bounds():
    scorer = HeuristicScorer(keywords=["ai", "chips"])
    scored = scorer.score_item(_item("AI chips", score=10**6, comments=10**5))
    assert 0.0 <= scored.score <= 1.0
    assert scored.score == pytest.approx(1.0)


def test_long_summary_is_trimmed():
    scored = HeuristicScorer().score_item(_item("T", summary="word " * 200))
    assert len(scored.summary) <= 300 and scored.summary.endswith("…")


def test_config_scorer_settings():
    cfg = Config.from_env({})
    assert cfg.scorer == "passthrough" and cfg.score_keywords == []
    cfg = Config.from_env({"SIFTLINE_SCORER": " Heuristic ", "SIFTLINE_SCORE_KEYWORDS": "AI, open source,"})
    assert cfg.scorer == "heuristic"
    assert cfg.score_keywords == ["AI", "open source"]
    with pytest.raises(ValueError):
        Config.from_env({"SIFTLINE_SCORER": "magic"})


def test_build_scorer_selects_implementation():
    assert isinstance(cli.build_scorer(Config.from_env({})), PassThroughScorer)
    cfg = Config.from_env({"SIFTLINE_SCORER": "heuristic", "SIFTLINE_SCORE_KEYWORDS": "llm"})
    scorer = cli.build_scorer(cfg)
    assert isinstance(scorer, HeuristicScorer)
    assert scorer.keywords == ["llm"]
    assert isinstance(cli.build_pipeline(cfg).scorer, HeuristicScorer)

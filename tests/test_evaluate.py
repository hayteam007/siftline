import json
from pathlib import Path

import pytest

from siftline.scoring import HeuristicScorer, LLMScorer, PassThroughScorer
from siftline.scoring.evaluate import (
    EvalReport,
    LabelledItem,
    evaluate,
    load_eval_set,
    parse_eval_set,
    roc_auc,
)
from siftline.scoring.llm import LLMError

FIXTURE = Path(__file__).parent / "fixtures" / "eval_items.json"
KEYWORDS = ["vulnerability", "outage", "interest rates", "earthquake", "AI Act", "ETF", "model", "kernel"]


@pytest.fixture(scope="module")
def eval_set():
    return load_eval_set(FIXTURE)


def _completion(results):
    content = json.dumps({"results": results})
    return json.dumps({"choices": [{"message": {"role": "assistant", "content": content}}]})


class ScriptedLLM:
    """Fake chat-completions transport that scores each item by its title."""

    def __init__(self, score_for_title):
        self.score_for_title = score_for_title
        self.requests = 0

    def __call__(self, url, headers, body, timeout):
        self.requests += 1
        user = json.loads(body)["messages"][1]["content"]
        batch = json.loads(user[user.index("["):])
        return _completion([
            {"id": d["id"], "score": self.score_for_title(d["title"]), "reason": "fake", "summary": d["title"]}
            for d in batch
        ])


def _llm(transport, **kw):
    return LLMScorer("sk-test", "fake-model", transport=transport, sleep=lambda s: None, **kw)


def _labels(eval_set):
    return {e.item.title: e.important for e in eval_set}


def test_fixture_is_balanced_and_well_formed(eval_set):
    assert len(eval_set) == 16
    assert sum(e.important for e in eval_set) == 8
    assert len({e.item.fingerprint for e in eval_set}) == 16


def test_perfect_fake_llm_separates_the_set(eval_set):
    labels = _labels(eval_set)
    fake = ScriptedLLM(lambda title: 0.9 if labels[title] else 0.2)
    report = evaluate(_llm(fake, batch_size=5), eval_set, threshold=0.7)
    assert fake.requests == 4  # 16 items in batches of 5
    assert (report.true_positives, report.false_positives) == (8, 0)
    assert (report.true_negatives, report.false_negatives) == (8, 0)
    assert report.precision == report.recall == report.f1 == report.accuracy == 1.0
    assert report.auc == 1.0
    assert report.misses == []


def test_noisy_fake_llm_reports_misses_and_ranking(eval_set):
    labels = _labels(eval_set)
    missed = "Linux kernel 6.x released with new scheduler"
    false_alarm = "Sunset over the lake from my backyard"

    def score(title):
        if title == missed:
            return 0.5
        if title == false_alarm:
            return 0.8
        return 0.9 if labels[title] else 0.2

    report = evaluate(_llm(ScriptedLLM(score)), eval_set, threshold=0.7)
    assert (report.true_positives, report.false_positives, report.false_negatives) == (7, 1, 1)
    assert report.precision == pytest.approx(7 / 8)
    assert report.recall == pytest.approx(7 / 8)
    assert report.accuracy == pytest.approx(14 / 16)
    assert report.auc == pytest.approx(63 / 64)
    assert sorted(report.misses) == sorted([(missed, 0.5, True), (false_alarm, 0.8, False)])
    text = report.format()
    assert "missed: 0.50  " + missed in text
    assert "false alarm: 0.80  " + false_alarm in text


def test_threshold_controls_what_gets_through(eval_set):
    flat = ScriptedLLM(lambda title: 0.6)
    strict = evaluate(_llm(flat), eval_set, threshold=0.7)
    loose = evaluate(_llm(flat), eval_set, threshold=0.5)
    assert strict.true_positives + strict.false_positives == 0
    assert strict.precision == 0.0 and strict.recall == 0.0
    assert loose.true_positives + loose.false_positives == 16
    assert loose.recall == 1.0 and loose.precision == 0.5
    assert strict.auc == loose.auc == 0.5  # constant scores carry no ranking signal


def test_llm_outage_evaluates_like_the_heuristic_fallback(eval_set):
    def down(url, headers, body, timeout):
        raise LLMError("HTTP 503", status=503)

    heuristic = HeuristicScorer(keywords=KEYWORDS)
    via_llm = evaluate(_llm(down, max_retries=1, fallback=heuristic), eval_set)
    direct = evaluate(heuristic, eval_set)
    assert via_llm == direct


def test_heuristic_baseline_beats_chance(eval_set):
    # regression guard for the no-LLM fallback: keep it clearly better than random
    report = evaluate(HeuristicScorer(keywords=KEYWORDS), eval_set, threshold=0.7)
    assert report.auc >= 0.85
    assert report.precision >= 0.75
    assert report.recall >= 0.75


def test_passthrough_flags_everything(eval_set):
    report = evaluate(PassThroughScorer(), eval_set, threshold=0.7)
    assert report.recall == 1.0
    assert report.precision == 0.5


def test_roc_auc_handles_ties_and_single_class():
    assert roc_auc([0.5, 0.5], [True, False]) == 0.5
    assert roc_auc([0.9, 0.1, 0.4], [True, False, True]) == 1.0
    assert roc_auc([0.9, 0.8], [True, True]) == 0.5


def test_empty_report_metrics_are_zero():
    report = EvalReport(threshold=0.7, total=0, true_positives=0, false_positives=0,
                        true_negatives=0, false_negatives=0, auc=0.5)
    assert report.precision == report.recall == report.f1 == report.accuracy == 0.0


@pytest.mark.parametrize(
    "data, message",
    [
        ([], "non-empty JSON list"),
        ({"title": "x"}, "non-empty JSON list"),
        (["nope"], "must be an object"),
        ([{"title": " ", "important": True}], "non-empty 'title'"),
        ([{"title": "x", "important": "yes"}], "boolean 'important'"),
        ([{"title": "x", "important": False, "extra": [1]}], "non-object 'extra'"),
    ],
)
def test_parse_eval_set_rejects_bad_input(data, message):
    with pytest.raises(ValueError, match=message):
        parse_eval_set(data)


def test_evaluate_validates_threshold_and_scorer_output(eval_set):
    with pytest.raises(ValueError, match="threshold"):
        evaluate(PassThroughScorer(), eval_set, threshold=1.5)

    class Short(PassThroughScorer):
        def score(self, items):
            return super().score(items)[:-1]

    with pytest.raises(ValueError, match="15 results for 16 items"):
        evaluate(Short(), eval_set)


def test_labelled_item_defaults_from_minimal_entry():
    (entry,) = parse_eval_set([{"title": "Only a title", "important": True}])
    assert entry == LabelledItem(item=entry.item, important=True)
    assert entry.item.source == "eval" and entry.item.url == "" and entry.item.extra == {}

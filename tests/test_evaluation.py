"""
Gates on the evaluations (scripts/evaluate.py). The thresholds are the measured
results; a change that makes a rule, the duplicate check or the model worse fails here.
"""

import pytest

from scripts.evaluate import render_model
from src.evaluation.duplicates_eval import (
    PAIRS_PER_SCENARIO,
    evaluate_duplicates,
    render_duplicates,
)
from src.evaluation.metrics import binary_counts, prf
from src.evaluation.rules_eval import build_corpus, evaluate_rules, render_rules
from src.prediction.model_card import holdout_evaluation
from src.validation.rules import RULES


@pytest.fixture(scope="module")
def rules_report():
    return evaluate_rules()


@pytest.fixture(scope="module")
def duplicates_report():
    return evaluate_duplicates()


# ---------- Helpers ----------


def test_prf_and_counts():
    assert binary_counts([(1, 1), (1, 0), (0, 1), (0, 0), (0, 0)]) == (1, 1, 1, 2)
    scores = prf(tp=8, fp=2, fn=2)
    assert scores["precision"] == 0.8 and scores["recall"] == 0.8 and scores["f1"] == 0.8
    assert prf(0, 0, 0)["precision"] is None


# ---------- Validation rules ----------


def test_corpus_is_deterministic_and_covers_every_rule():
    first, second = build_corpus(), build_corpus()
    assert [c.xml for c in first] == [c.xml for c in second]
    assert len(first) >= 1000
    expected_rules = {code for c in first for code in c.rules}
    assert expected_rules == {rule.code for rule in RULES}
    assert {"VALID", "INVALID", "REQUIRES_REVIEW", "REJECTED"} == {c.status for c in first}


def test_every_rule_has_perfect_precision_and_recall(rules_report):
    assert rules_report["disagreements"] == []
    for code, m in rules_report["per_rule"].items():
        assert m["tp"] > 0, f"{code} is never exercised by the corpus"
        assert m["precision"] == 1.0 and m["recall"] == 1.0, code


def test_overall_status_matches_the_ground_truth(rules_report):
    assert rules_report["status_accuracy"] == 1.0
    assert rules_report["exact_matches"] == rules_report["cases"]
    for status, m in rules_report["per_status"].items():
        assert m["precision"] == 1.0 and m["recall"] == 1.0, status


def test_rules_report_renders_tables(rules_report):
    text = render_rules(rules_report)
    assert "| `missing_id` |" in text and "Confusion matrix" in text
    assert "Disagreements" not in text


# ---------- Duplicate detection ----------


def test_exact_duplicates_are_always_found_and_never_invented(duplicates_report):
    exact = duplicates_report["exact"]
    assert exact["tp"] == 2 * PAIRS_PER_SCENARIO
    assert exact["fp"] == 0 and exact["fn"] == 0


def test_likely_duplicates_meet_the_measured_floor(duplicates_report):
    likely = duplicates_report["likely"]
    # 0.80 each: the two deliberate trade-offs (see duplicates_eval) account for all errors.
    assert likely["precision"] >= 0.80
    assert likely["recall"] >= 0.80


def test_flags_point_at_the_right_earlier_invoice(duplicates_report):
    assert duplicates_report["points_at_original"] == duplicates_report["caught"]


def test_no_original_is_flagged(duplicates_report):
    assert duplicates_report["originals_flagged"] == 0


def test_near_misses_that_must_not_be_flagged(duplicates_report):
    must_stay_clear = [
        "different number, amount and date",
        "same number, different supplier",
        "amount one cent off, different number",
        "same amount, different number, a month apart",
        "same amount, different number, no dates",
    ]
    for name in must_stay_clear:
        assert dict(duplicates_report["scenarios"][name]["got"]) == {"none": PAIRS_PER_SCENARIO}


def test_documented_trade_offs_stay_as_documented(duplicates_report):
    scenarios = duplicates_report["scenarios"]
    flagged = scenarios["same amount, different number, within the window"]["got"]
    assert dict(flagged) == {"likely": PAIRS_PER_SCENARIO}
    missed = scenarios["resent without a supplier"]["got"]
    assert dict(missed) == {"none": PAIRS_PER_SCENARIO}


def test_duplicates_report_renders_tables(duplicates_report):
    text = render_duplicates(duplicates_report)
    assert "| exact duplicate |" in text and "By scenario" in text


# ---------- Risk model regression gate ----------


def test_model_holdout_does_not_regress(synthetic_batch):
    # Measured on the default dataset (seed 42): accuracy 0.96, precision 1.00,
    # recall 0.9111, ROC AUC 0.9731. Each floor leaves a 0.02 tolerance.
    holdout = holdout_evaluation(synthetic_batch["df"])
    model = holdout["model"]
    assert model["accuracy"] >= 0.94
    assert model["precision"] >= 0.98
    assert model["recall"] >= 0.89
    assert model["roc_auc"] >= 0.95
    assert holdout["same_calls_as_rules"] is True
    # The model must not be worse than the rules alone at ranking files.
    assert model["roc_auc"] >= holdout["rules_baseline"]["roc_auc"] - 0.01


def test_model_table_renders(synthetic_batch):
    text = render_model(holdout_evaluation(synthetic_batch["df"]))
    assert "| risk model | 0.96 |" in text

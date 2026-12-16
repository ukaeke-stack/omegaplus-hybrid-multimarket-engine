from dataclasses import replace
from datetime import datetime, timezone, timedelta

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.evaluation.expected_goals_holdout import (
    _over_2_5_probability,
    evaluate_expected_goals_holdout,
)
from omegaplus_engine.models.governed_expected_goals import (
    GovernedExpectedGoalsInputs,
    fit_governed_expected_goals,
)

FIT = datetime(2025, 8, 1, tzinfo=timezone.utc)
EVAL_END = datetime(2025, 9, 1, tzinfo=timezone.utc)


TEST_SOURCE = DataSource(source_id="test", provider_name="Synthetic test source",
                        source_type="public_dataset", enabled=True, training_approved=True)

TEST_SOURCE = DataSource(source_id="test", provider_name="Synthetic test source",
                        source_type="public_dataset", enabled=True, training_approved=True)

def record(mid, day, home="A", away="B", hg=2, ag=1):
    kickoff = FIT + timedelta(days=day)
    return MatchRecord(mid, kickoff, "League", home, away, hg, ag, "test",
                       kickoff + timedelta(days=1))


def make_candidate():
    training = tuple([
        record("t1", -20, "A", "B", 2, 1),
        record("t2", -19, "B", "A", 0, 2),
        record("t3", -18, "A", "C", 3, 0),
        record("t4", -17, "C", "B", 1, 2),
        record("t5", -16, "B", "C", 1, 1),
        record("t6", -15, "C", "A", 2, 1),
    ])
    inputs = GovernedExpectedGoalsInputs(
        training_records=training,
        dataset_fingerprint="a" * 64,
        readiness_audit_fingerprint="b" * 64,
        fit_cutoff_utc=FIT,
        row_sources={row.match_id: row.source for row in training},
        source_registry={TEST_SOURCE.source_id: TEST_SOURCE},
    )
    return fit_governed_expected_goals(
        inputs, training_authorized=True, minimum_rows=5
    )


def test_poisson_total_probability_is_bounded_and_monotonic():
    low = _over_2_5_probability(0.5, 0.5)
    high = _over_2_5_probability(1.5, 1.5)
    assert 0 <= low <= 1
    assert 0 <= high <= 1
    assert high > low


def test_evaluates_later_holdout_and_returns_proper_metrics():
    candidate = make_candidate()
    holdout = tuple(record(f"h{i}", i, hg=(i % 4), ag=(i % 2)) for i in range(1, 11))
    report = evaluate_expected_goals_holdout(
        candidate, holdout, evaluation_cutoff_utc=EVAL_END, minimum_rows=10
    )
    assert report["market_scope"] == "over_2_5"
    assert report["metrics"]["sample_size"] == 10
    assert 0 <= report["metrics"]["brier_score"] <= 1
    assert report["metrics"]["log_loss"] >= 0
    assert report["promotion_eligible"] is False
    assert report["production_authorized"] is False
    assert report["evidence_fingerprint"].startswith("sha256:")


def test_rejects_training_overlap_duplicate_and_unsorted_holdout():
    candidate = make_candidate()
    with pytest.raises(ValueError, match="overlaps"):
        evaluate_expected_goals_holdout(
            candidate, (record("overlap", -1),),
            evaluation_cutoff_utc=EVAL_END, minimum_rows=1,
        )
    duplicate = (record("dup", 1), record("dup", 2))
    with pytest.raises(ValueError, match="unique"):
        evaluate_expected_goals_holdout(
            candidate, duplicate, evaluation_cutoff_utc=EVAL_END, minimum_rows=1
        )
    unsorted = (record("later", 2), record("earlier", 1))
    with pytest.raises(ValueError, match="chronologically"):
        evaluate_expected_goals_holdout(
            candidate, unsorted, evaluation_cutoff_utc=EVAL_END, minimum_rows=1
        )


def test_rejects_invalid_window_and_insufficient_holdout():
    candidate = make_candidate()
    with pytest.raises(ValueError, match="later than"):
        evaluate_expected_goals_holdout(
            candidate, (record("h1", 1),),
            evaluation_cutoff_utc=FIT, minimum_rows=1,
        )
    with pytest.raises(ValueError, match="at least"):
        evaluate_expected_goals_holdout(
            candidate, (record("h1", 1),),
            evaluation_cutoff_utc=EVAL_END, minimum_rows=2,
        )


def test_rejects_downstream_authorized_candidate():
    candidate = replace(make_candidate(), production_authorized=True)
    with pytest.raises(PermissionError, match="not authorized"):
        evaluate_expected_goals_holdout(
            candidate, (record("h1", 1),),
            evaluation_cutoff_utc=EVAL_END, minimum_rows=1,
        )

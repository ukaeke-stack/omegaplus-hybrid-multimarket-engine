from dataclasses import replace
from datetime import datetime, timedelta, timezone
import hashlib

import pytest

from omegaplus_engine.data.source_registry import DataSource

from omegaplus_engine.evaluation.over25_logistic_holdout import (
    Over25LogisticHoldoutRow,
    evaluate_over25_logistic_holdout,
)
from omegaplus_engine.models.over25_logistic import (
    FEATURES,
    Over25TrainingRow,
    fit_over25_logistic_candidate,
)

UTC = timezone.utc
FIT = datetime(2025, 1, 1, tzinfo=UTC)
END = datetime(2025, 4, 1, tzinfo=UTC)


def training_rows(count=240):
    rows = []
    start = FIT - timedelta(days=count)
    for i in range(count):
        high = i % 4 in (0, 1)
        values = {
            "home_goals_for_avg": 1.8 if high else 0.8,
            "home_goals_against_avg": 1.2 if high else 0.7,
            "away_goals_for_avg": 1.5 if high else 0.6,
            "away_goals_against_avg": 1.1 if high else 0.8,
            "competition_goals_per_match": 2.9 if high else 1.8,
        }
        rows.append(Over25TrainingRow(
            f"train-{i}", start + timedelta(days=i), values, int(high)
        ))
    return tuple(rows)


TEST_SOURCE = DataSource(
    source_id="approved-holdout-test-source", provider_name="Synthetic test source",
    source_type="public_dataset", enabled=True, training_approved=True,
)


def candidate():
    rows = training_rows()
    return fit_over25_logistic_candidate(
        rows, dataset_fingerprint="a" * 64,
        fit_cutoff_utc=FIT, training_authorized=True,
        row_sources={row.match_id: TEST_SOURCE.source_id for row in rows},
        source_registry={TEST_SOURCE.source_id: TEST_SOURCE},
    )


def holdout_rows(count=24):
    result = []
    for i in range(count):
        high = i % 4 in (0, 1)
        values = {
            "home_goals_for_avg": 1.8 if high else 0.8,
            "home_goals_against_avg": 1.2 if high else 0.7,
            "away_goals_for_avg": 1.5 if high else 0.6,
            "away_goals_against_avg": 1.1 if high else 0.8,
            "competition_goals_per_match": 2.9 if high else 1.8,
        }
        kickoff = FIT + timedelta(days=i + 1)
        result.append(Over25LogisticHoldoutRow(
            f"holdout-{i}", kickoff, kickoff - timedelta(days=1),
            values, int(high), hashlib.sha256(f"evidence-{i}".encode()).hexdigest(),
        ))
    return tuple(result)


def test_scores_frozen_candidate_on_later_point_in_time_holdout():
    report = evaluate_over25_logistic_holdout(
        candidate(), holdout_rows(), evaluation_cutoff_utc=END, minimum_rows=20
    )
    assert report["market_scope"] == "over_2_5"
    assert report["metrics"]["sample_size"] == 24
    assert 0 <= report["metrics"]["brier_score"] <= 1
    assert report["metrics"]["log_loss"] >= 0
    assert len(report["holdout_dataset_fingerprint"]) == 64
    assert report["evidence_fingerprint"].startswith("sha256:")
    assert report["promotion_eligible"] is False
    assert report["forecasting_authorized"] is False
    assert report["production_authorized"] is False


def test_rejects_training_overlap_duplicate_and_unsorted_rows():
    fitted = candidate()
    rows = list(holdout_rows())
    rows[0] = replace(rows[0], kickoff_utc=FIT - timedelta(seconds=1))
    with pytest.raises(ValueError, match="overlaps"):
        evaluate_over25_logistic_holdout(fitted, rows, evaluation_cutoff_utc=END, minimum_rows=20)
    rows = list(holdout_rows())
    rows[1] = replace(rows[1], match_id=rows[0].match_id)
    with pytest.raises(ValueError, match="unique"):
        evaluate_over25_logistic_holdout(fitted, rows, evaluation_cutoff_utc=END, minimum_rows=20)
    rows = list(holdout_rows())
    rows[1], rows[2] = rows[2], rows[1]
    with pytest.raises(ValueError, match="chronologically"):
        evaluate_over25_logistic_holdout(fitted, rows, evaluation_cutoff_utc=END, minimum_rows=20)


def test_rejects_features_not_available_before_kickoff_and_bad_evidence_hash():
    fitted = candidate()
    rows = list(holdout_rows())
    rows[0] = replace(rows[0], features_available_at_utc=rows[0].kickoff_utc)
    with pytest.raises(ValueError, match="not available before kickoff"):
        evaluate_over25_logistic_holdout(fitted, rows, evaluation_cutoff_utc=END, minimum_rows=20)
    rows = list(holdout_rows())
    rows[0] = replace(rows[0], feature_evidence_fingerprint="not-a-hash")
    with pytest.raises(ValueError, match="SHA-256"):
        evaluate_over25_logistic_holdout(fitted, rows, evaluation_cutoff_utc=END, minimum_rows=20)


def test_rejects_invalid_cutoff_insufficient_rows_and_downstream_authorization():
    fitted = candidate()
    with pytest.raises(ValueError, match="later than"):
        evaluate_over25_logistic_holdout(fitted, holdout_rows(), evaluation_cutoff_utc=FIT, minimum_rows=20)
    with pytest.raises(ValueError, match="at least"):
        evaluate_over25_logistic_holdout(fitted, holdout_rows(10), evaluation_cutoff_utc=END, minimum_rows=20)
    with pytest.raises(PermissionError, match="downstream authorization"):
        evaluate_over25_logistic_holdout(
            replace(fitted, production_authorized=True),
            holdout_rows(), evaluation_cutoff_utc=END, minimum_rows=20,
        )

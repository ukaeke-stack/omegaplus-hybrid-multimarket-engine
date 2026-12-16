from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.evaluation.paired_over25_comparison import (
    evaluate_paired_over25_candidates,
)

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)
FP_A = "a" * 64
FP_B = "b" * 64
FP_D = "d" * 64


def inputs(**overrides):
    values = {
        "labels": [0, 1, 0, 1],
        "match_ids": ["m1", "m2", "m3", "m4"],
        "kickoff_times_utc": [BASE + timedelta(days=i) for i in range(4)],
        "baseline_probabilities": [0.2, 0.7, 0.4, 0.6],
        "specialist_probabilities": [0.1, 0.8, 0.3, 0.7],
        "baseline_training_fingerprint": FP_A,
        "specialist_training_fingerprint": FP_B,
        "evaluation_dataset_fingerprint": FP_D,
        "baseline_fit_cutoff_utc": BASE - timedelta(days=10),
        "specialist_fit_cutoff_utc": BASE - timedelta(days=5),
        "evaluation_cutoff_utc": BASE + timedelta(days=5),
        "minimum_rows": 4,
    }
    values.update(overrides)
    return values


def test_compares_models_on_same_chronological_rows_and_returns_metrics():
    result = evaluate_paired_over25_candidates(**inputs())
    assert result["market_scope"] == "over_2_5"
    assert result["baseline_metrics"]["sample_size"] == 4
    assert result["specialist_metrics"]["sample_size"] == 4
    assert result["comparison"]["brier_score_delta_specialist_minus_baseline"] < 0
    assert result["promotion_eligible"] is False
    assert result["forecasting_authorized"] is False
    assert result["production_authorized"] is False
    assert result["evidence_fingerprint"].startswith("sha256:")


def test_rejects_mismatched_array_lengths():
    values = inputs()
    values["specialist_probabilities"] = [0.5]
    with pytest.raises(ValueError, match="equal lengths"):
        evaluate_paired_over25_candidates(**values)


def test_rejects_duplicate_ids_and_unsorted_dates():
    values = inputs()
    values["match_ids"] = ["m1", "m1", "m3", "m4"]
    with pytest.raises(ValueError, match="unique"):
        evaluate_paired_over25_candidates(**values)
    values = inputs()
    values["kickoff_times_utc"] = [BASE, BASE + timedelta(days=2), BASE + timedelta(days=1), BASE + timedelta(days=3)]
    with pytest.raises(ValueError, match="chronologically"):
        evaluate_paired_over25_candidates(**values)


def test_rejects_holdout_before_later_model_cutoff_and_bad_evaluation_window():
    values = inputs()
    values["kickoff_times_utc"] = [BASE - timedelta(days=6), *values["kickoff_times_utc"][1:]]
    with pytest.raises(ValueError, match="overlaps"):
        evaluate_paired_over25_candidates(**values)
    values = inputs()
    values["evaluation_cutoff_utc"] = BASE - timedelta(days=6)
    with pytest.raises(ValueError, match="later than both"):
        evaluate_paired_over25_candidates(**values)


def test_rejects_invalid_probability_label_fingerprint_and_small_sample():
    values = inputs()
    values["baseline_probabilities"] = [0.2, 1.1, 0.4, 0.6]
    with pytest.raises(ValueError, match="probability"):
        evaluate_paired_over25_candidates(**values)
    values = inputs()
    values["labels"] = [0, True, 0, 1]
    with pytest.raises(ValueError, match="integer 0 or 1"):
        evaluate_paired_over25_candidates(**values)
    values = inputs()
    values["specialist_training_fingerprint"] = "bad"
    with pytest.raises(ValueError, match="SHA-256"):
        evaluate_paired_over25_candidates(**values)
    values = inputs()
    values["minimum_rows"] = 5
    with pytest.raises(ValueError, match="at least"):
        evaluate_paired_over25_candidates(**values)


def test_evidence_is_deterministic():
    first = evaluate_paired_over25_candidates(**inputs())
    second = evaluate_paired_over25_candidates(**inputs())
    assert first["evidence_fingerprint"] == second["evidence_fingerprint"]

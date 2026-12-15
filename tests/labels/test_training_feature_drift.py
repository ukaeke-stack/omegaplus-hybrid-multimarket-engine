from __future__ import annotations

import copy

import pytest

from omegaplus_engine.labels.training_feature_drift import audit_historical_feature_drift


def _row(index, day, value, missing=None):
    # Keep the feature distribution stable across chronological partitions;
    # only timestamps and match identifiers advance.
    features = {"shots_for_avg": value, "possession_avg": 50 + (index % 10)}
    if missing == "shots_for_avg":
        features["shots_for_avg"] = None
    return {
        "target_match_id": f"match-{index}",
        "target_kickoff_utc": f"2025-{day}T12:00:00Z",
        "features": features,
    }


def _dataset():
    return {
        "dataset_fingerprint": "f" * 64,
        "splits": {
            "train": [_row(i, f"01-{i + 1:02d}", float(i)) for i in range(10)],
            "validation": [_row(i + 10, f"02-{i + 1:02d}", float(i)) for i in range(10)],
            "test": [_row(i + 20, f"03-{i + 1:02d}", float(i)) for i in range(10)],
        },
    }


def test_stable_chronological_features_pass():
    report = audit_historical_feature_drift(_dataset())
    assert report["passed"] is True
    assert report["feature_count"] == 2
    assert report["features"]["shots_for_avg"]["comparisons"]["test"]["population_stability_index"] == 0
    assert report["model_training_authorized"] is False


def test_distribution_shift_is_detected():
    data = _dataset()
    data["splits"]["test"] = [_row(i + 20, f"03-{i + 1:02d}", 100.0 + i) for i in range(10)]
    report = audit_historical_feature_drift(data, maximum_population_stability_index=0.1)
    assert "feature_distribution_drift:shots_for_avg:test" in report["violations"]


def test_missingness_shift_is_detected():
    data = _dataset()
    data["splits"]["validation"] = [
        _row(i + 10, f"02-{i + 1:02d}", float(i), missing="shots_for_avg" if i < 5 else None)
        for i in range(10)
    ]
    report = audit_historical_feature_drift(data, maximum_missingness_delta=0.2)
    assert "feature_missingness_drift:shots_for_avg:validation" in report["violations"]


def test_report_is_deterministic_and_input_is_not_mutated():
    data = _dataset()
    before = copy.deepcopy(data)
    first = audit_historical_feature_drift(data)
    second = audit_historical_feature_drift(data)
    assert first["report_fingerprint"] == second["report_fingerprint"]
    assert data == before


def test_overlapping_chronological_splits_are_rejected():
    data = _dataset()
    data["splits"]["validation"][0]["target_kickoff_utc"] = "2025-01-05T12:00:00Z"
    with pytest.raises(ValueError, match="chronologically ordered"):
        audit_historical_feature_drift(data)


def test_non_finite_values_and_invalid_thresholds_are_rejected():
    data = _dataset()
    data["splits"]["train"][0]["features"]["shots_for_avg"] = float("nan")
    with pytest.raises(ValueError, match="finite numeric"):
        audit_historical_feature_drift(data)
    with pytest.raises(ValueError, match="maximum_missingness_delta"):
        audit_historical_feature_drift(_dataset(), maximum_missingness_delta=-0.1)

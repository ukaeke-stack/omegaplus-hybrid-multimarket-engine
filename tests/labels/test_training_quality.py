from __future__ import annotations

import pytest

from omegaplus_engine.labels.training_quality import assess_training_dataset_quality


def _dataset():
    def row(match_id, label, goals):
        return {
            "target_match_id": match_id,
            "target_kickoff_utc": "2024-08-01T15:00:00Z",
            "competition_id": "league-a",
            "label": label,
            "features": {"team": {"goals_avg": goals, "rate": 0.5}},
        }
    return {
        "dataset_fingerprint": "a" * 64,
        "splits": {
            "train": [row("t1", 0, 1.2), row("t2", 1, 2.1)],
            "validation": [row("v1", 0, 1.1), row("v2", 1, 2.2)],
            "test": [row("x1", 0, 1.3), row("x2", 1, 2.3)],
        },
    }


def _assess(dataset, **overrides):
    policy = {
        "minimum_examples_per_split": 2,
        "minimum_examples_per_class": 1,
        "maximum_missing_feature_rate": 0.25,
    }
    policy.update(overrides)
    return assess_training_dataset_quality(dataset, **policy)


def test_balanced_dataset_passes_and_reports_competition_and_calendar_year():
    result = _assess(_dataset())
    assert result["passed"] is True
    assert result["quality_score"] == 100
    assert result["splits"]["train"]["class_counts"] == {"under": 1, "over": 1}
    assert result["splits"]["train"]["competition_counts"] == {"league-a": 2}
    assert result["splits"]["train"]["calendar_year_counts"] == {"2024": 2}
    assert result["splits"]["train"]["country_coverage"].startswith("unavailable")


def test_class_imbalance_and_small_split_are_rejected():
    dataset = _dataset()
    dataset["splits"]["train"][1]["label"] = 0
    result = _assess(dataset, minimum_examples_per_class=1)
    assert result["passed"] is False
    assert "train:class_count_below_minimum" in result["failures"]


def test_missing_values_and_exact_duplicate_features_are_measured_and_gated():
    dataset = _dataset()
    dataset["splits"]["train"][0]["features"]["team"]["goals_avg"] = None
    dataset["splits"]["train"][1]["features"] = dataset["splits"]["train"][0]["features"].copy()
    result = _assess(dataset, maximum_missing_feature_rate=0.1)
    assert result["passed"] is False
    assert "train:missing_feature_rate_exceeded" in result["failures"]
    assert "train:exact_duplicate_rate_exceeded" in result["failures"]


def test_quality_policy_is_explicit_and_validated():
    with pytest.raises(ValueError, match="minimum_examples_per_split"):
        _assess(_dataset(), minimum_examples_per_split=0)
    with pytest.raises(ValueError, match="maximum_missing_feature_rate"):
        _assess(_dataset(), maximum_missing_feature_rate=1.1)


def test_report_fingerprint_is_deterministic_and_does_not_mutate_dataset():
    dataset = _dataset()
    before = repr(dataset)
    first = _assess(dataset)
    second = _assess(dataset)
    assert first["quality_report_fingerprint"] == second["quality_report_fingerprint"]
    assert repr(dataset) == before
    assert first["model_training_authorized"] is False

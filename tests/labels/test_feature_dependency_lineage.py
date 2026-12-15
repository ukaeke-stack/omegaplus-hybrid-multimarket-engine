from __future__ import annotations

import pytest

from omegaplus_engine.labels.feature_dependency_lineage import audit_feature_dependency_lineage


def row(match_id, day, dependency_ids):
    return {
        "target_match_id": match_id,
        "target_kickoff_utc": f"2025-01-{day}T12:00:00Z",
        "prediction_cutoff_utc": f"2025-01-{day}T09:00:00Z",
        "features": {"recent_form": {"value": 1.0, "dependency_match_ids": dependency_ids}},
    }


def dataset():
    return {
        "splits": {
            "train": [row("train-target", "10", ["historical-1"])],
            "validation": [row("validation-target", "20", ["train-target"])],
            "test": [row("test-target", "30", ["validation-target"])],
        }
    }


def registry():
    return {
        "historical-1": {"kickoff_utc": "2025-01-01T12:00:00Z", "split": "historical"},
        "train-target": {"kickoff_utc": "2025-01-10T12:00:00Z", "split": "train"},
        "validation-target": {"kickoff_utc": "2025-01-20T12:00:00Z", "split": "validation"},
    }


def test_historical_and_prior_split_dependencies_pass():
    result = audit_feature_dependency_lineage(dataset(), match_registry=registry())
    assert result["passed"] is True
    assert result["dependency_count"] == 3
    assert result["model_training_authorized"] is False


def test_unknown_dependency_fails_closed():
    data = dataset()
    data["splits"]["train"][0]["features"]["recent_form"]["dependency_match_ids"] = ["unknown"]
    result = audit_feature_dependency_lineage(data, match_registry=registry())
    assert result["passed"] is False
    assert result["unresolved_dependency_ids"] == ["unknown"]
    assert any("feature_dependency_unresolved" in item for item in result["violations"])


def test_future_dependency_and_later_split_dependency_are_detected():
    data = dataset()
    data["splits"]["train"][0]["features"]["recent_form"]["dependency_match_ids"] = ["validation-target"]
    result = audit_feature_dependency_lineage(data, match_registry=registry())
    assert any("feature_dependency_after_cutoff:train" in item for item in result["violations"])
    assert any("feature_dependency_from_later_split:train" in item for item in result["violations"])


def test_duplicate_dependency_ids_are_rejected():
    data = dataset()
    data["splits"]["test"][0]["features"]["recent_form"]["dependency_match_ids"] = [
        "validation-target", "validation-target"
    ]
    with pytest.raises(ValueError, match="contains duplicates"):
        audit_feature_dependency_lineage(data, match_registry=registry())


def test_invalid_registry_timestamp_and_split_are_rejected():
    with pytest.raises(ValueError, match="include a timezone"):
        audit_feature_dependency_lineage(
            dataset(),
            match_registry={"bad": {"kickoff_utc": "2025-01-01T12:00:00", "split": "historical"}},
        )
    with pytest.raises(ValueError, match="split is unsupported"):
        audit_feature_dependency_lineage(
            dataset(),
            match_registry={"bad": {"kickoff_utc": "2025-01-01T12:00:00Z", "split": "future"}},
        )

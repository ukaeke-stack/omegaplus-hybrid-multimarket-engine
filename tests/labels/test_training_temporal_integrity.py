from __future__ import annotations

import copy

import pytest

from omegaplus_engine.labels.training_temporal_integrity import audit_feature_temporal_integrity


def _row(index, day, feature_available=None, event_time=None, ingested=None, **extra):
    feature = {
        "value": float(index),
        "available_at_utc": feature_available or f"2025-01-{day}T08:00:00Z",
        "source_event_time_utc": event_time or f"2025-01-{day}T07:00:00Z",
        "ingested_at_utc": ingested or f"2025-01-{day}T08:05:00Z",
        **extra,
    }
    return {
        "target_match_id": f"match-{index}",
        "target_kickoff_utc": f"2025-01-{day}T12:00:00Z",
        "prediction_cutoff_utc": f"2025-01-{day}T09:00:00Z",
        "features": {"recent_form": feature},
    }


def _dataset():
    return {
        "dataset_fingerprint": "a" * 64,
        "splits": {
            "train": [_row(i, f"{i + 1:02d}") for i in range(5)],
            "validation": [_row(i + 5, f"{i + 6:02d}") for i in range(5)],
            "test": [_row(i + 10, f"{i + 11:02d}") for i in range(5)],
        },
    }


def test_valid_pre_cutoff_features_pass():
    report = audit_feature_temporal_integrity(_dataset())
    assert report["passed"] is True
    assert report["row_count"] == 15
    assert report["model_training_authorized"] is False


def test_late_arriving_data_is_detected_even_if_event_predates_cutoff():
    data = _dataset()
    data["splits"]["test"][0]["features"]["recent_form"]["ingested_at_utc"] = "2025-01-11T09:30:00Z"
    report = audit_feature_temporal_integrity(data)
    assert "feature_ingested_after_prediction_cutoff:test:match-10:recent_form" in report["violations"]


def test_post_kickoff_and_post_cutoff_feature_values_are_detected():
    data = _dataset()
    feature = data["splits"]["validation"][0]["features"]["recent_form"]
    feature["available_at_utc"] = "2025-01-06T09:30:00Z"
    feature["source_event_time_utc"] = "2025-01-06T12:30:00Z"
    report = audit_feature_temporal_integrity(data)
    assert "feature_unavailable_at_prediction_cutoff:validation:match-5:recent_form" in report["violations"]
    assert "feature_source_event_after_prediction_cutoff:validation:match-5:recent_form" in report["violations"]
    assert "feature_source_event_after_target_kickoff:validation:match-5:recent_form" in report["violations"]


def test_target_outcome_dependency_and_own_match_reference_are_detected():
    data = _dataset()
    feature = data["splits"]["train"][0]["features"]["recent_form"]
    feature["depends_on_target_outcome"] = True
    feature["dependency_match_ids"] = ["match-0"]
    report = audit_feature_temporal_integrity(data)
    assert "feature_depends_on_target_outcome:train:match-0:recent_form" in report["violations"]
    assert "feature_references_own_target_match:train:match-0:recent_form" in report["violations"]


def test_missing_availability_metadata_fails_closed_by_default():
    data = _dataset()
    del data["splits"]["test"][0]["features"]["recent_form"]["available_at_utc"]
    report = audit_feature_temporal_integrity(data)
    assert "feature_availability_timestamp_missing:test:match-10:recent_form" in report["violations"]


def test_cutoff_after_kickoff_and_split_overlap_are_detected():
    data = _dataset()
    data["splits"]["train"][0]["prediction_cutoff_utc"] = "2025-01-01T12:01:00Z"
    report = audit_feature_temporal_integrity(data)
    assert "prediction_cutoff_after_kickoff:train:match-0" in report["violations"]
    data = _dataset()
    data["splits"]["validation"][0]["prediction_cutoff_utc"] = "2025-01-05T08:00:00Z"
    report = audit_feature_temporal_integrity(data)
    assert "dataset_splits_not_chronologically_ordered" in report["violations"]


def test_deterministic_report_and_no_input_mutation():
    data = _dataset()
    before = copy.deepcopy(data)
    first = audit_feature_temporal_integrity(data)
    second = audit_feature_temporal_integrity(data)
    assert first["report_fingerprint"] == second["report_fingerprint"]
    assert data == before


def test_invalid_timestamps_and_dependency_shapes_are_rejected():
    data = _dataset()
    data["splits"]["train"][0]["features"]["recent_form"]["available_at_utc"] = "not-a-date"
    with pytest.raises(ValueError, match="valid ISO-8601"):
        audit_feature_temporal_integrity(data)
    data = _dataset()
    data["splits"]["train"][0]["features"]["recent_form"]["dependency_match_ids"] = "match-0"
    with pytest.raises(ValueError, match="must be a list"):
        audit_feature_temporal_integrity(data)

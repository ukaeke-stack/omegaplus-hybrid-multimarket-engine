from __future__ import annotations

import copy

import pytest

from omegaplus_engine.labels.training_readiness import assess_historical_dataset_readiness


def _row():
    return {"label": 1, "label_provenance": {
        "result_status": "final", "source_id": "provider-a",
        "source_url": "https://example.test/results", "licence_reference": "licence-a",
        "availability_evidence_ref": "evidence:result",
    }}


def _dataset():
    return {
        "dataset_fingerprint": "c" * 64,
        "competition_coverage": [{
            "competition_id": "league-a", "season": "2025-26",
            "expected_match_count": 100, "observed_match_count": 95,
        }],
        "source_registry": [{
            "source_id": "provider-a", "reliability_score": 0.95,
            "last_verified_at_utc": "2026-12-01T00:00:00Z",
        }],
        "splits": {"train": [_row(), _row()], "validation": [_row()], "test": [_row()]},
    }


def test_complete_recent_dataset_passes_readiness_gate():
    report = assess_historical_dataset_readiness(
        _dataset(), assessed_at_utc="2026-12-15T07:00:00Z"
    )
    assert report["ready_for_next_research_gate"] is True
    assert report["labels"]["label_completeness"] == 1.0
    assert report["coverage"]["mean_coverage_ratio"] == 0.95
    assert report["model_training_authorized"] is False


def test_low_coverage_stale_and_unreliable_sources_are_rejected():
    data = _dataset()
    data["competition_coverage"][0]["observed_match_count"] = 50
    data["source_registry"][0]["reliability_score"] = 0.4
    data["source_registry"][0]["last_verified_at_utc"] = "2025-01-01T00:00:00Z"
    report = assess_historical_dataset_readiness(
        data, assessed_at_utc="2026-12-15T07:00:00Z"
    )
    assert "coverage_below_threshold:league-a:2025-26" in report["violations"]
    assert "source_reliability_below_threshold:provider-a" in report["violations"]
    assert "source_verification_stale:provider-a" in report["violations"]


def test_incomplete_labels_and_unregistered_provenance_fail_closed():
    data = _dataset()
    data["splits"]["test"][0]["label"] = None
    data["splits"]["validation"][0]["label_provenance"]["source_id"] = "unknown"
    report = assess_historical_dataset_readiness(
        data, assessed_at_utc="2026-12-15T07:00:00Z"
    )
    assert "label_missing_or_not_final:test:0" in report["violations"]
    assert "incomplete_or_unregistered_label_source:validation:0" in report["violations"]


def test_report_is_deterministic_and_does_not_mutate_dataset():
    data = _dataset()
    before = copy.deepcopy(data)
    args = {"assessed_at_utc": "2026-12-15T07:00:00Z"}
    first = assess_historical_dataset_readiness(data, **args)
    second = assess_historical_dataset_readiness(data, **args)
    assert first["readiness_report_fingerprint"] == second["readiness_report_fingerprint"]
    assert data == before


@pytest.mark.parametrize("bad", ["2026-12-15T07:00:00", "not-a-date"])
def test_assessment_timestamp_must_be_timezone_aware(bad):
    with pytest.raises(ValueError):
        assess_historical_dataset_readiness(_dataset(), assessed_at_utc=bad)

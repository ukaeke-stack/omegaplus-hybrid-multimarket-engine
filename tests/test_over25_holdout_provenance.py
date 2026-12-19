from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.learning.over25_holdout_provenance import (
    audit_over25_holdout_provenance,
)

ARTIFACTS = {
    "model_version": "model-17",
    "benchmark_version": "benchmark-4",
    "feature_schema_version": "features-9",
    "scoring_code_version": "scoring-3",
    "evaluation_plan_version": "plan-2",
}


def fixture_records():
    base = datetime(2026, 1, 1, tzinfo=timezone.utc)
    records = []
    for index, split in enumerate(("train", "validation", "holdout")):
        kickoff = base + timedelta(days=index + 2)
        prediction = kickoff - timedelta(hours=2)
        records.append({
            "dataset_id": "dataset-2026-a",
            "fixture_id": f"fixture-{index}",
            "split": split,
            "kickoff_at": kickoff.isoformat(),
            "prediction_at": prediction.isoformat(),
            "settlement_at": (kickoff + timedelta(hours=2)).isoformat(),
            "settlement_source": "official-match-centre",
            "source_record_id": f"record-{index}",
            "features": [
                {"name": "pre_match_form",
                 "available_at": (kickoff - timedelta(days=1)).isoformat()},
                {"name": "league_position",
                 "available_at": (kickoff - timedelta(hours=3)).isoformat()},
            ],
        })
    return records


def audit(records, cutoff="2026-01-01T00:00:00+00:00"):
    return audit_over25_holdout_provenance(
        records, dataset_id="dataset-2026-a",
        collection_cutoff_at=cutoff, frozen_artifacts=ARTIFACTS,
    )


def test_clean_manifest_passes_structural_and_timing_checks_only():
    report = audit(fixture_records())
    assert report["structural_audit_passed"] is True
    assert report["feature_timing_checks_passed"] is True
    assert report["split_separation_passed"] is True
    assert report["collection_completeness_passed"] is True
    assert report["source_authenticity_verified"] is False
    assert report["holdout_custody_verified"] is False
    assert report["artifact_immutability_verified"] is False
    assert report["forecasting_authorized"] is False
    assert report["production_authorized"] is False


def test_detects_fixture_overlap_between_splits():
    records = fixture_records()
    records[2]["fixture_id"] = records[0]["fixture_id"]
    report = audit(records)
    assert report["structural_audit_passed"] is False
    assert any(item["code"] == "cross_split_fixture_overlap"
               for item in report["findings"])


def test_detects_post_kickoff_and_post_prediction_features():
    records = fixture_records()
    records[2]["features"][0]["available_at"] = "2026-01-05T00:01:00+00:00"
    report = audit(records)
    codes = {item["code"] for item in report["findings"]}
    assert "feature_available_after_prediction" in codes
    assert "post_kickoff_feature" in codes
    assert report["feature_timing_checks_passed"] is False


def test_detects_prediction_timestamp_after_kickoff():
    records = fixture_records()
    records[0]["prediction_at"] = "2026-01-04T00:00:00+00:00"
    report = audit(records, cutoff="2026-01-05T00:00:00+00:00")
    assert any(item["code"] == "prediction_not_pre_match"
               for item in report["findings"])


def test_historical_collection_after_prediction_is_valid_when_settlements_are_included():
    records = fixture_records()
    report = audit(records, cutoff="2026-01-10T00:00:00+00:00")
    assert report["feature_timing_checks_passed"] is True
    assert report["collection_completeness_passed"] is True
    assert not any(item["code"] == "collection_cutoff_before_settlement"
                   for item in report["findings"])


def test_detects_collection_cutoff_before_fixture_settlement():
    records = fixture_records()
    report = audit(records, cutoff="2026-01-03T00:00:00+00:00")
    assert any(item["code"] == "collection_cutoff_before_settlement"
               for item in report["findings"])
    assert report["collection_completeness_passed"] is False


def test_requires_all_three_splits_and_exact_artifact_manifest():
    records = fixture_records()[:2]
    report = audit(records)
    assert any(item["code"] == "missing_split" for item in report["findings"])
    with pytest.raises(ValueError, match="exact required artifact versions"):
        audit_over25_holdout_provenance(
            fixture_records(), dataset_id="dataset-2026-a",
            collection_cutoff_at="2026-01-01T00:00:00+00:00",
            frozen_artifacts={"model_version": "only-one"},
        )


def test_rejects_naive_timestamps_and_duplicate_feature_names():
    records = fixture_records()
    records[0]["kickoff_at"] = "2026-01-03T00:00:00"
    with pytest.raises(ValueError, match="include a timezone"):
        audit(records)
    records = fixture_records()
    records[0]["features"].append(records[0]["features"][0])
    with pytest.raises(ValueError, match="duplicate feature name"):
        audit(records)


def test_detects_non_chronological_split_boundaries():
    records = fixture_records()
    records[2]["kickoff_at"] = "2026-01-02T12:00:00+00:00"
    records[2]["prediction_at"] = "2026-01-02T10:00:00+00:00"
    records[2]["features"][0]["available_at"] = "2026-01-01T12:00:00+00:00"
    records[2]["features"][1]["available_at"] = "2026-01-02T09:00:00+00:00"
    report = audit(records)
    assert any(item["code"] == "split_temporal_order_violation"
               for item in report["findings"])
    assert report["split_separation_passed"] is False


def test_equal_split_boundary_is_rejected():
    records = fixture_records()
    records[1]["kickoff_at"] = records[0]["kickoff_at"]
    records[1]["prediction_at"] = "2026-01-02T10:00:00+00:00"
    records[1]["features"][0]["available_at"] = "2026-01-01T12:00:00+00:00"
    records[1]["features"][1]["available_at"] = "2026-01-02T09:00:00+00:00"
    report = audit(records)
    assert any(item["code"] == "split_temporal_order_violation"
               for item in report["findings"])
    assert report["split_separation_passed"] is False

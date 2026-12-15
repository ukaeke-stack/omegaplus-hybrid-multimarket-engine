from __future__ import annotations
import copy
from omegaplus_engine.labels.training_integrity import audit_training_dataset_integrity

def _row(match_id, day, feature):
    return {
        "target_match_id": match_id,
        "target_kickoff_utc": f"2024-08-{day:02d}T15:00:00Z",
        "features": {"form": {"goals": feature}},
        "feature_provenance": {"home_team_overall": [{
            "match_id": f"source-{match_id}",
            "available_at_utc": f"2024-08-{day - 1:02d}T12:00:00Z",
            "availability_evidence_ref": "evidence:feature",
            "source_id": "provider-a",
            "source_url": "https://example.test/feature",
            "licence_reference": "licence-a",
        }]},
        "label": 1,
        "label_provenance": {
            "available_at_utc": f"2024-08-{day:02d}T18:00:00Z",
            "availability_evidence_ref": "evidence:result",
            "source_id": "provider-b",
            "source_url": "https://example.test/result",
            "licence_reference": "licence-b",
            "result_status": "final",
        },
    }

def _dataset():
    return {"dataset_fingerprint": "b" * 64, "splits": {
        "train": [_row("t1", 1, 1.0), _row("t2", 2, 2.0)],
        "validation": [_row("v1", 3, 3.0)],
        "test": [_row("x1", 4, 4.0)],
    }}

def test_valid_dataset_passes_temporal_and_provenance_audit():
    result = audit_training_dataset_integrity(_dataset())
    assert result["passed"] is True
    assert result["chronological_split_order_verified"] is True
    assert result["feature_provenance_entries_checked"] == 4
    assert result["label_provenance_entries_checked"] == 4

def test_target_reused_across_splits_is_rejected():
    data = _dataset()
    data["splits"]["validation"].append(copy.deepcopy(data["splits"]["train"][0]))
    result = audit_training_dataset_integrity(data)
    assert any(v.startswith("target_appears_in_multiple_splits") for v in result["violations"])

def test_feature_and_label_timing_leaks_are_rejected():
    data = _dataset()
    data["splits"]["train"][0]["feature_provenance"]["home_team_overall"][0]["available_at_utc"] = "2024-08-01T15:00:00Z"
    data["splits"]["train"][1]["label_provenance"]["available_at_utc"] = "2024-08-02T14:00:00Z"
    result = audit_training_dataset_integrity(data)
    assert any(v.startswith("feature_source_not_available_before_kickoff") for v in result["violations"])
    assert "label_available_before_target_kickoff:train:t2" in result["violations"]

def test_cross_split_exact_feature_duplicates_are_gated():
    data = _dataset()
    data["splits"]["validation"][0]["features"] = copy.deepcopy(data["splits"]["train"][0]["features"])
    result = audit_training_dataset_integrity(data, maximum_cross_split_duplicate_feature_rate=0.0)
    assert result["cross_split_exact_feature_duplicate_rows"] == 2
    assert "cross_split_exact_feature_duplicate_rate_exceeded" in result["violations"]

def test_report_is_deterministic_and_input_is_unchanged():
    data = _dataset()
    before = copy.deepcopy(data)
    first = audit_training_dataset_integrity(data)
    second = audit_training_dataset_integrity(data)
    assert first["integrity_report_fingerprint"] == second["integrity_report_fingerprint"]
    assert data == before

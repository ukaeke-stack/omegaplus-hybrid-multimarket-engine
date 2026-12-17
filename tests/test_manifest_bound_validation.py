from copy import deepcopy
import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.manifest_bound_validation import (
    validate_manifest_bound_retraining_evidence,
)

SHA = "a" * 64


def manifest(dataset_id, role, start, end, cutoff, created, fixture_id):
    metadata = {
        "dataset_id": dataset_id,
        "dataset_role": role,
        "source_name": "licensed-provider",
        "source_reference": f"export-{dataset_id}",
        "access_basis": "contract-ref",
        "label_schema": "full_time_goals_v1",
        "window_start_utc": start,
        "window_end_utc": end,
        "settlement_cutoff_utc": cutoff,
        "created_at_utc": created,
    }
    rows = [{
        "fixture_id": fixture_id,
        "kickoff_at_utc": start,
        "settled_at_utc": end,
        "target": 3,
        "source_reference": f"match-{fixture_id}",
    }]
    return build_dataset_manifest(metadata, rows)


BASELINE = manifest(
    "baseline-season", "train", "2024-01-01T00:00:00Z",
    "2024-12-31T00:00:00Z", "2025-01-02T00:00:00Z",
    "2025-01-03T00:00:00Z", "fixture-baseline",
)
CANDIDATE = manifest(
    "candidate-season", "train", "2024-01-01T00:00:00Z",
    "2024-12-31T00:00:00Z", "2025-01-02T00:00:00Z",
    "2025-01-03T00:00:00Z", "fixture-candidate",
)
HOLDOUT = manifest(
    "holdout-season", "holdout", "2025-02-01T00:00:00Z",
    "2025-03-01T00:00:00Z", "2025-03-02T00:00:00Z",
    "2025-03-03T00:00:00Z", "fixture-holdout",
)


def evidence():
    return {
        "schema": "omegaplus-retraining-validation-evidence-v1",
        "evaluation_id": "eval-001",
        "preregistration_fingerprint": SHA,
        "holdout_dataset_fingerprint": HOLDOUT["manifest_fingerprint"],
        "baseline_model_fingerprint": "b" * 64,
        "candidate_model_fingerprint": "c" * 64,
        "baseline_training_data_fingerprint": BASELINE["manifest_fingerprint"],
        "candidate_training_data_fingerprint": CANDIDATE["manifest_fingerprint"],
        "training_cutoff_utc": "2025-01-02T00:00:00Z",
        "holdout_start_utc": "2025-02-01T00:00:00Z",
        "holdout_end_utc": "2025-03-01T00:00:00Z",
        "evaluated_at_utc": "2025-03-02T00:00:00Z",
        "paired_sample_size": 150,
        "baseline_metric": 0.60,
        "candidate_metric": 0.65,
        "metric_direction": "higher_is_better",
        "paired_confidence_interval_lower_bound": 0.01,
        "paired_test_p_value": 0.02,
        "same_holdout_for_both_models": True,
        "preregistration_verified": True,
        "holdout_integrity_verified": True,
    }


def validate(data=None, baseline=BASELINE, candidate=CANDIDATE, holdout=HOLDOUT):
    return validate_manifest_bound_retraining_evidence(
        evidence() if data is None else data,
        baseline_training_manifest=baseline,
        candidate_training_manifest=candidate,
        holdout_manifest=holdout,
        minimum_sample_size=100,
    )


def test_manifest_bound_report_passes_and_is_fingerprint_stable():
    report = validate()
    assert report["validation_passed"] is True
    assert report["dataset_manifests_verified"] is True
    assert report["training_holdout_fixture_overlap"] is False
    assert report["dataset_manifest_fingerprints"]["holdout"] == HOLDOUT["manifest_fingerprint"]
    assert report["report_id"] == "retrainval_" + report["report_fingerprint"][:24]


def test_rejects_training_fingerprint_not_bound_to_manifest():
    data = evidence()
    data["candidate_training_data_fingerprint"] = "d" * 64
    with pytest.raises(ValueError, match="candidate_training_data_fingerprint"):
        validate(data)


def test_rejects_wrong_dataset_role():
    wrong_role = manifest(
        "wrong-role", "validation", "2024-01-01T00:00:00Z",
        "2024-12-31T00:00:00Z", "2025-01-02T00:00:00Z",
        "2025-01-03T00:00:00Z", "fixture-wrong-role",
    )
    with pytest.raises(ValueError, match="dataset_role=train"):
        validate(baseline=wrong_role)


def test_rejects_holdout_window_mismatch():
    altered = deepcopy(HOLDOUT)
    altered["metadata"]["window_end_utc"] = "2025-03-02T00:00:00Z"
    with pytest.raises(ValueError):
        validate(holdout=altered)


def test_rejects_training_manifest_after_training_cutoff():
    late = manifest(
        "late-train", "train", "2024-01-01T00:00:00Z",
        "2025-01-01T00:00:00Z", "2025-01-03T00:00:00Z",
        "2025-01-04T00:00:00Z", "fixture-late",
    )
    data = evidence()
    data["baseline_training_data_fingerprint"] = late["manifest_fingerprint"]
    with pytest.raises(ValueError, match="beyond the declared training cutoff"):
        validate(data, baseline=late)


def test_rejects_tampered_manifest():
    tampered = deepcopy(HOLDOUT)
    tampered["rows"][0]["target"] = 4
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        validate(holdout=tampered)


def test_rejects_evaluation_before_holdout_settlement_cutoff():
    data = evidence()
    data["evaluated_at_utc"] = "2025-03-01T12:00:00Z"
    with pytest.raises(ValueError, match="settlement cutoff"):
        validate(data)


def test_rejects_fixture_leakage_between_training_and_holdout():
    leaking_holdout = manifest(
        "leaking-holdout", "holdout", "2025-02-01T00:00:00Z",
        "2025-03-01T00:00:00Z", "2025-03-02T00:00:00Z",
        "2025-03-03T00:00:00Z", "fixture-baseline",
    )
    data = evidence()
    data["holdout_dataset_fingerprint"] = leaking_holdout["manifest_fingerprint"]
    with pytest.raises(ValueError, match="overlap training manifests"):
        validate(data, holdout=leaking_holdout)

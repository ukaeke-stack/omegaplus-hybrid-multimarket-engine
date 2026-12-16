from datetime import datetime, timedelta, timezone
import hashlib, json, sqlite3
import pytest
from omegaplus_engine.learning.retraining_validation import (
    RetrainingValidationRegistry, validate_retraining_evidence,
)

NOW = datetime(2026, 12, 17, 12, tzinfo=timezone.utc)
def sha(value):
    return hashlib.sha256(value.encode()).hexdigest()
def evidence():
    return {
        "schema": "omegaplus-retraining-validation-evidence-v1",
        "evaluation_id": "eval-001",
        "preregistration_fingerprint": sha("plan"),
        "holdout_dataset_fingerprint": sha("holdout"),
        "baseline_model_fingerprint": sha("baseline-model"),
        "candidate_model_fingerprint": sha("candidate-model"),
        "baseline_training_data_fingerprint": sha("old-training"),
        "candidate_training_data_fingerprint": sha("new-training"),
        "training_cutoff_utc": (NOW-timedelta(days=40)).isoformat(),
        "holdout_start_utc": (NOW-timedelta(days=20)).isoformat(),
        "holdout_end_utc": (NOW-timedelta(days=10)).isoformat(),
        "evaluated_at_utc": NOW.isoformat(),
        "paired_sample_size": 500,
        "baseline_metric": 0.52,
        "candidate_metric": 0.58,
        "metric_direction": "higher_is_better",
        "paired_confidence_interval_lower_bound": 0.01,
        "paired_test_p_value": 0.02,
        "same_holdout_for_both_models": True,
        "preregistration_verified": True,
        "holdout_integrity_verified": True,
    }

def test_valid_evidence_passes_but_does_not_authorize_release():
    report = validate_retraining_evidence(evidence())
    assert report["validation_passed"] is True
    assert report["champion_selection_authorized"] is False
    assert report["forecasting_authorized"] is False
    assert report["production_authorized"] is False

def test_insufficient_sample_fails_gate():
    report = validate_retraining_evidence(evidence(), minimum_sample_size=1000)
    assert report["validation_passed"] is False
    assert report["checks"]["minimum_sample_size_met"] is False

def test_non_significant_result_fails_gate():
    data = evidence(); data["paired_test_p_value"] = 0.2
    assert not validate_retraining_evidence(data)["validation_passed"]

def test_confidence_interval_crossing_zero_fails_gate():
    data = evidence(); data["paired_confidence_interval_lower_bound"] = -0.01
    assert not validate_retraining_evidence(data)["validation_passed"]

def test_lower_is_better_metric_direction():
    data = evidence(); data["metric_direction"] = "lower_is_better"
    data["baseline_metric"] = 0.7; data["candidate_metric"] = 0.6
    assert validate_retraining_evidence(data)["validation_passed"]

def test_holdout_reuse_must_be_explicitly_confirmed():
    data = evidence(); data["same_holdout_for_both_models"] = False
    with pytest.raises(ValueError, match="same paired holdout"):
        validate_retraining_evidence(data)

def test_missing_integrity_attestation_rejected():
    data = evidence(); data["holdout_integrity_verified"] = False
    with pytest.raises(ValueError, match="integrity must be verified"):
        validate_retraining_evidence(data)

def test_training_after_holdout_start_rejected():
    data = evidence(); data["training_cutoff_utc"] = (NOW-timedelta(days=5)).isoformat()
    with pytest.raises(ValueError, match="training cutoff"):
        validate_retraining_evidence(data)

def test_tampered_or_extra_fields_rejected():
    data = evidence(); data["unreviewed_override"] = True
    with pytest.raises(ValueError, match="exact registered schema"):
        validate_retraining_evidence(data)

def test_registry_append_only_and_tamper_evident():
    report = validate_retraining_evidence(evidence())
    registry = RetrainingValidationRegistry()
    try:
        assert registry.record(report) == report["report_id"]
        registry.record(report)
        assert len(registry.records()) == 1
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            registry._db.execute("DELETE FROM retraining_validation_reports")
    finally:
        registry.close()

def test_registry_rejects_modified_report():
    report = validate_retraining_evidence(evidence())
    report["validation_passed"] = False
    registry = RetrainingValidationRegistry()
    try:
        with pytest.raises(ValueError, match="fingerprint mismatch"):
            registry.record(report)
    finally:
        registry.close()

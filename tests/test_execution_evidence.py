from copy import deepcopy

import pytest

from omegaplus_engine.learning.execution_evidence import validate_execution_evidence


def setup():
    attestation = {
        "source_commit_sha": "a" * 64,
        "model_artifact_fingerprint": "b" * 64,
        "attestation_fingerprint": "c" * 64,
    }
    evidence = {
        "schema": "omegaplus-training-execution-evidence-v1",
        "provider": "github-actions", "provider_run_id": "50000000000",
        "provider_run_url": "https://github.com/example/repo/actions/runs/50000000000",
        "repository": "example/repo", "commit_sha": "a" * 64,
        "workflow_path": ".github/workflows/tests.yml", "run_conclusion": "success",
        "run_started_at_utc": "2025-02-01T10:00:00Z",
        "run_completed_at_utc": "2025-02-01T10:05:00Z",
        "jobs": [
            {"job_id": 101, "name": "tests", "conclusion": "success"},
            {"job_id": 102, "name": "artifact", "conclusion": "success"},
        ],
        "artifact_uri": "https://artifacts.example/model.bin",
        "artifact_version": "version-7", "artifact_sha256": "b" * 64,
        "training_attestation_fingerprint": "c" * 64,
        "recorded_at_utc": "2025-02-01T10:06:00Z",
    }
    return evidence, attestation


def validate(evidence, attestation):
    return validate_execution_evidence(
        evidence, training_attestation=attestation, expected_repository="example/repo"
    )


def test_validates_execution_bindings_deterministically():
    evidence, attestation = setup()
    report = validate(evidence, attestation)
    assert report == validate(evidence, attestation)
    assert report["repository_commit_binding_verified"] is True
    assert report["provider_response_authenticated"] is False
    assert report["forecasting_authorized"] is False


@pytest.mark.parametrize("field,value,message", [
    ("repository", "other/repo", "repository"),
    ("commit_sha", "d" * 64, "commit"),
    ("run_conclusion", "failure", "did not succeed"),
    ("artifact_sha256", "d" * 64, "artifact digest"),
    ("training_attestation_fingerprint", "d" * 64, "attestation fingerprint"),
])
def test_rejects_mismatched_execution_bindings(field, value, message):
    evidence, attestation = setup()
    evidence[field] = value
    with pytest.raises(ValueError, match=message):
        validate(evidence, attestation)


def test_rejects_failed_job():
    evidence, attestation = setup()
    evidence["jobs"][0]["conclusion"] = "failure"
    with pytest.raises(ValueError, match="every required provider job"):
        validate(evidence, attestation)


def test_rejects_duplicate_job_ids():
    evidence, attestation = setup()
    evidence["jobs"][1]["job_id"] = evidence["jobs"][0]["job_id"]
    with pytest.raises(ValueError, match="unique"):
        validate(evidence, attestation)


def test_rejects_missing_jobs():
    evidence, attestation = setup()
    evidence["jobs"] = []
    with pytest.raises(ValueError, match="non-empty"):
        validate(evidence, attestation)


def test_rejects_out_of_order_timestamps():
    evidence, attestation = setup()
    evidence["recorded_at_utc"] = "2025-02-01T10:04:00Z"
    with pytest.raises(ValueError, match="out of order"):
        validate(evidence, attestation)


def test_rejects_unknown_fields():
    evidence, attestation = setup()
    evidence["signature_valid"] = True
    with pytest.raises(ValueError, match="exact schema"):
        validate(evidence, attestation)


def test_rejects_malformed_artifact_digest():
    evidence, attestation = setup()
    evidence["artifact_sha256"] = "bad"
    with pytest.raises(ValueError, match="SHA-256"):
        validate(evidence, attestation)


def test_rejects_non_mapping_attestation():
    evidence, _ = setup()
    with pytest.raises(ValueError, match="mapping"):
        validate(evidence, [])

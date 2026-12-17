from copy import deepcopy
import hashlib
import io
import zipfile

import pytest

from omegaplus_engine.learning.github_actions_evidence import build_github_actions_evidence


def fixtures():
    model_bytes = b"trained model fixture bytes"
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("model/model.bin", model_bytes)
    archive_bytes = archive_buffer.getvalue()
    attestation = {
        "source_commit_sha": "a" * 40,
        "model_artifact_fingerprint": hashlib.sha256(model_bytes).hexdigest(),
        "attestation_fingerprint": "c" * 64,
    }
    run = {
        "id": 5001,
        "repository": {"full_name": "owner/repo"},
        "head_sha": "a" * 40,
        "status": "completed",
        "conclusion": "success",
        "path": ".github/workflows/train.yml",
        "run_started_at": "2026-01-01T10:00:00Z",
        "updated_at": "2026-01-01T10:05:00Z",
        "html_url": "https://github.com/owner/repo/actions/runs/5001",
    }
    jobs = {"jobs": [
        {"id": 61, "name": "train", "status": "completed", "conclusion": "success", "completed_at": "2026-01-01T10:04:00Z"},
        {"id": 62, "name": "package", "status": "completed", "conclusion": "success", "completed_at": "2026-01-01T10:05:00Z"},
    ]}
    artifacts = {"artifacts": [{
        "id": 71, "name": "trained-model", "expired": False,
        "digest": "sha256:" + hashlib.sha256(archive_bytes).hexdigest(),
        "archive_download_url": "https://api.github.com/repos/owner/repo/actions/artifacts/71/zip",
    }]}
    return run, jobs, artifacts, attestation, archive_bytes


def build(run, jobs, artifacts, attestation, archive_bytes):
    return build_github_actions_evidence(
        run, jobs, artifacts, expected_repository="owner/repo",
        expected_commit_sha="a" * 40, artifact_name="trained-model",
        training_attestation=attestation, recorded_at_utc="2026-01-01T10:06:00Z",
        artifact_archive_bytes=archive_bytes, artifact_member_path="model/model.bin",
    )


def test_builds_deterministic_github_provider_evidence():
    run, jobs, artifacts, attestation, archive_bytes = fixtures()
    first = build(run, jobs, artifacts, attestation, archive_bytes)
    second = build(run, jobs, artifacts, attestation, archive_bytes)
    assert first == second
    assert first["provider"] == "github-actions"
    assert first["provider_snapshot_shape_validated"] is True
    assert first["provider_response_authenticated"] is False
    assert first["artifact_bytes_fetched_or_hashed_here"] is True
    assert first["github_archive_sha256_verified"] is True
    assert first["model_member_sha256_verified"] is True
    assert first["github_artifact_id"] == 71


@pytest.mark.parametrize("field,value", [
    ("head_sha", "d" * 40),
    ("status", "in_progress"),
    ("conclusion", "failure"),
])
def test_rejects_run_mismatch_or_failure(field, value):
    run, jobs, artifacts, attestation, archive_bytes = fixtures()
    run[field] = value
    with pytest.raises(ValueError):
        build(run, jobs, artifacts, attestation, archive_bytes)


def test_rejects_repository_mismatch():
    run, jobs, artifacts, attestation, archive_bytes = fixtures()
    run["repository"]["full_name"] = "other/repo"
    with pytest.raises(ValueError, match="repository mismatch"):
        build(run, jobs, artifacts, attestation, archive_bytes)


def test_rejects_failed_or_incomplete_job():
    run, jobs, artifacts, attestation, archive_bytes = fixtures()
    jobs["jobs"][0]["conclusion"] = "failure"
    with pytest.raises(ValueError, match="did not complete"):
        build(run, jobs, artifacts, attestation, archive_bytes)


def test_rejects_duplicate_job_ids():
    run, jobs, artifacts, attestation, archive_bytes = fixtures()
    jobs["jobs"][1]["id"] = jobs["jobs"][0]["id"]
    with pytest.raises(ValueError, match="duplicate"):
        build(run, jobs, artifacts, attestation, archive_bytes)


def test_requires_exactly_one_named_nonexpired_artifact():
    run, jobs, artifacts, attestation, archive_bytes = fixtures()
    artifacts["artifacts"].append(deepcopy(artifacts["artifacts"][0]))
    with pytest.raises(ValueError, match="exactly one"):
        build(run, jobs, artifacts, attestation, archive_bytes)
    artifacts["artifacts"].pop()
    artifacts["artifacts"][0]["expired"] = True
    with pytest.raises(ValueError, match="expired"):
        build(run, jobs, artifacts, attestation, archive_bytes)


def test_rejects_missing_or_mismatched_artifact_digest():
    run, jobs, artifacts, attestation, archive_bytes = fixtures()
    del artifacts["artifacts"][0]["digest"]
    with pytest.raises(ValueError, match="digest"):
        build(run, jobs, artifacts, attestation, archive_bytes)
    artifacts["artifacts"][0]["digest"] = "sha256:" + "d" * 64
    with pytest.raises(ValueError, match="downloaded artifact archive bytes"):
        build(run, jobs, artifacts, attestation, archive_bytes)


def test_rejects_invalid_response_shapes_and_timestamps():
    run, jobs, artifacts, attestation, archive_bytes = fixtures()
    with pytest.raises(ValueError, match="jobs array"):
        build(run, {"jobs": "not-an-array"}, artifacts, attestation, archive_bytes)
    run["updated_at"] = "2025-12-31T09:00:00Z"
    with pytest.raises(ValueError, match="timestamps"):
        build(run, jobs, artifacts, attestation, archive_bytes)


def test_rejects_model_member_digest_mismatch():
    run, jobs, artifacts, attestation, archive_bytes = fixtures()
    attestation["model_artifact_fingerprint"] = "d" * 64
    with pytest.raises(ValueError, match="extracted model bytes"):
        build(run, jobs, artifacts, attestation, archive_bytes)


def test_rejects_missing_model_member_and_invalid_zip():
    run, jobs, artifacts, attestation, archive_bytes = fixtures()
    with pytest.raises(ValueError, match="requested model file"):
        build_github_actions_evidence(
            run, jobs, artifacts, expected_repository="owner/repo",
            expected_commit_sha="a" * 40, artifact_name="trained-model",
            training_attestation=attestation, recorded_at_utc="2026-01-01T10:06:00Z",
            artifact_archive_bytes=archive_bytes, artifact_member_path="missing.bin",
        )
    with pytest.raises(ValueError, match="do not match"):
        build_github_actions_evidence(
            run, jobs, artifacts, expected_repository="owner/repo",
            expected_commit_sha="a" * 40, artifact_name="trained-model",
            training_attestation=attestation, recorded_at_utc="2026-01-01T10:06:00Z",
            artifact_archive_bytes=b"not a zip archive", artifact_member_path="model/model.bin",
        )

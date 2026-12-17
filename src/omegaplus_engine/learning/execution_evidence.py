"""Validate a declared CI execution and immutable-artifact evidence contract.

The module checks consistency and content fingerprints only. It does not fetch
or authenticate provider API responses, storage objects, or signatures.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json


_SCHEMA = "omegaplus-training-execution-evidence-v1"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _time(value, field):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _digest(value, field):
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError(f"{field} must be a lowercase SHA-256 digest")
    return value


def validate_execution_evidence(
    evidence: Mapping,
    *,
    training_attestation: Mapping,
    expected_repository: str,
) -> dict:
    """Validate provider-run/job/artifact declarations against MODEL-36 output."""
    if not isinstance(training_attestation, Mapping):
        raise ValueError("training_attestation must be a mapping")
    if not isinstance(evidence, Mapping):
        raise ValueError("evidence must be a mapping")
    if not isinstance(expected_repository, str) or not expected_repository.strip():
        raise ValueError("expected_repository must be non-empty")

    required = {
        "schema", "provider", "provider_run_id", "provider_run_url",
        "repository", "commit_sha", "workflow_path", "run_conclusion",
        "run_started_at_utc", "run_completed_at_utc", "jobs",
        "artifact_uri", "artifact_version", "artifact_sha256",
        "training_attestation_fingerprint", "recorded_at_utc",
    }
    data = dict(evidence)
    if set(data) != required:
        raise ValueError("execution evidence does not match exact schema")
    if data["schema"] != _SCHEMA:
        raise ValueError("unsupported execution evidence schema")
    for field in ("provider", "provider_run_id", "provider_run_url", "repository",
                  "workflow_path", "artifact_uri", "artifact_version"):
        value = data[field]
        if not isinstance(value, str) or not value.strip() or len(value) > 2000:
            raise ValueError(f"{field} must be a non-empty string")
    if data["repository"] != expected_repository:
        raise ValueError("provider run repository does not match expected repository")
    if data["run_conclusion"] != "success":
        raise ValueError("provider workflow run did not succeed")
    if data["commit_sha"] != training_attestation.get("source_commit_sha"):
        raise ValueError("provider run commit does not match training attestation")
    artifact_digest = _digest(data["artifact_sha256"], "artifact_sha256")
    declared_artifact = _digest(training_attestation.get("model_artifact_fingerprint"),
                                "training_attestation.model_artifact_fingerprint")
    if artifact_digest != declared_artifact:
        raise ValueError("retrieved artifact digest does not match training attestation")
    attestation_fingerprint = _digest(data["training_attestation_fingerprint"],
                                      "training_attestation_fingerprint")
    if attestation_fingerprint != training_attestation.get("attestation_fingerprint"):
        raise ValueError("training attestation fingerprint mismatch")

    jobs = data["jobs"]
    if not isinstance(jobs, Sequence) or isinstance(jobs, (str, bytes)) or not jobs:
        raise ValueError("jobs must be a non-empty sequence")
    job_ids = set()
    normalized_jobs = []
    for index, job in enumerate(jobs):
        if not isinstance(job, Mapping) or set(job) != {"job_id", "name", "conclusion"}:
            raise ValueError(f"jobs[{index}] does not match exact schema")
        job_id, name, conclusion = job["job_id"], job["name"], job["conclusion"]
        if not isinstance(job_id, (str, int)) or isinstance(job_id, bool) or not str(job_id).strip():
            raise ValueError(f"jobs[{index}].job_id must be a non-empty ID")
        if str(job_id) in job_ids:
            raise ValueError("job IDs must be unique")
        job_ids.add(str(job_id))
        if not isinstance(name, str) or not name.strip():
            raise ValueError(f"jobs[{index}].name must be non-empty")
        if conclusion != "success":
            raise ValueError("every required provider job must conclude success")
        normalized_jobs.append({"job_id": str(job_id), "name": name.strip(), "conclusion": conclusion})

    started = _time(data["run_started_at_utc"], "run_started_at_utc")
    completed = _time(data["run_completed_at_utc"], "run_completed_at_utc")
    recorded = _time(data["recorded_at_utc"], "recorded_at_utc")
    if completed < started or recorded < completed:
        raise ValueError("workflow run timestamps are out of order")

    payload = {
        "schema": _SCHEMA,
        "provider": data["provider"].strip(),
        "provider_run_id": data["provider_run_id"].strip(),
        "provider_run_url": data["provider_run_url"].strip(),
        "repository": data["repository"],
        "commit_sha": data["commit_sha"],
        "workflow_path": data["workflow_path"].strip(),
        "run_conclusion": "success",
        "run_started_at_utc": started.isoformat().replace("+00:00", "Z"),
        "run_completed_at_utc": completed.isoformat().replace("+00:00", "Z"),
        "jobs": normalized_jobs,
        "artifact_uri": data["artifact_uri"].strip(),
        "artifact_version": data["artifact_version"].strip(),
        "artifact_sha256": artifact_digest,
        "training_attestation_fingerprint": attestation_fingerprint,
        "recorded_at_utc": recorded.isoformat().replace("+00:00", "Z"),
        "repository_commit_binding_verified": True,
        "successful_job_declarations_verified": True,
        "artifact_digest_declaration_matches_attestation": True,
        "provider_response_authenticated": False,
        "artifact_bytes_fetched_or_hashed_here": False,
        "immutable_storage_version_independently_verified": False,
        "research_only": True,
        "champion_selection_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "Provider run, job, and artifact metadata are caller-supplied declarations; no provider API response is fetched or authenticated.",
            "The artifact digest is compared with the training attestation but artifact bytes are not fetched or hashed by this validator.",
            "Artifact URI and version are not proven immutable or retrievable.",
            "Successful job declarations do not prove the executed pipeline used only train data.",
        ],
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return {**payload, "evidence_id": "execution_" + fingerprint[:24],
            "evidence_fingerprint": fingerprint}

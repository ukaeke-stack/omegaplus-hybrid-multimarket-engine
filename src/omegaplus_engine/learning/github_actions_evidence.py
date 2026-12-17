"""Normalize GitHub Actions REST snapshots into MODEL-37 evidence declarations.

This adapter validates response structure and cross-resource consistency. It
does not authenticate the API transport, download artifact bytes, or prove
that a workflow executed a training pipeline safely.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import io
import re
import stat
import zipfile

from .execution_evidence import validate_execution_evidence


_SHA256 = re.compile(r"^(?:sha256:)?([0-9a-f]{64})$")


def _required_text(obj: Mapping, key: str) -> str:
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"GitHub response field {key!r} must be non-empty text")
    return value.strip()


def _utc(value: str, field: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def build_github_actions_evidence(
    run: Mapping,
    jobs_response: Mapping,
    artifacts_response: Mapping,
    *,
    expected_repository: str,
    expected_commit_sha: str,
    artifact_name: str,
    training_attestation: Mapping,
    recorded_at_utc: str,
    artifact_archive_bytes: bytes,
    artifact_member_path: str,
) -> dict:
    """Build MODEL-37 evidence from GitHub Actions run/jobs/artifact API payloads.

    Inputs must be the unmodified JSON objects returned by the corresponding
    GitHub REST endpoints. The caller remains responsible for obtaining them
    from the intended GitHub origin over a trusted connection.
    """
    if not all(isinstance(x, Mapping) for x in (run, jobs_response, artifacts_response)):
        raise ValueError("run, jobs_response, and artifacts_response must be mappings")
    if not isinstance(training_attestation, Mapping):
        raise ValueError("training_attestation must be a mapping")
    if not isinstance(expected_repository, str) or not expected_repository.strip():
        raise ValueError("expected_repository must be non-empty")
    if not isinstance(expected_commit_sha, str) or not re.fullmatch(r"[0-9a-f]{40}", expected_commit_sha):
        raise ValueError("expected_commit_sha must be a lowercase 40-character Git SHA")
    if not isinstance(artifact_name, str) or not artifact_name.strip():
        raise ValueError("artifact_name must be non-empty")
    if not isinstance(artifact_archive_bytes, bytes) or not artifact_archive_bytes:
        raise ValueError("downloaded artifact archive bytes are required")
    if len(artifact_archive_bytes) > 268435456:
        raise ValueError("artifact archive exceeds 256 MiB safety limit")
    if not isinstance(artifact_member_path, str) or not artifact_member_path.strip() or artifact_member_path.startswith("/") or chr(92) in artifact_member_path or ".." in artifact_member_path.split("/"):
        raise ValueError("artifact_member_path must be a safe relative ZIP member path")

    run_id = run.get("id")
    if not isinstance(run_id, int) or isinstance(run_id, bool) or run_id <= 0:
        raise ValueError("GitHub workflow run id is invalid")
    repository = run.get("repository")
    if not isinstance(repository, Mapping) or _required_text(repository, "full_name") != expected_repository:
        raise ValueError("GitHub workflow repository mismatch")
    commit_sha = _required_text(run, "head_sha")
    if commit_sha != expected_commit_sha or commit_sha != training_attestation.get("source_commit_sha"):
        raise ValueError("GitHub workflow commit does not match expected training commit")
    if _required_text(run, "status") != "completed" or _required_text(run, "conclusion") != "success":
        raise ValueError("GitHub workflow run is not completed successfully")
    workflow_path = _required_text(run, "path")
    started = _required_text(run, "run_started_at")
    run_updated = _required_text(run, "updated_at")
    if _utc(run_updated, "run.updated_at") < _utc(started, "run_started_at"):
        raise ValueError("GitHub workflow run timestamps are out of order")

    jobs = jobs_response.get("jobs")
    if not isinstance(jobs, Sequence) or isinstance(jobs, (str, bytes)) or not jobs:
        raise ValueError("GitHub jobs response must contain a non-empty jobs array")
    normalized_jobs = []
    job_completion_times = []
    seen = set()
    for index, job in enumerate(jobs):
        if not isinstance(job, Mapping):
            raise ValueError(f"GitHub jobs[{index}] must be an object")
        job_id = job.get("id")
        if not isinstance(job_id, int) or isinstance(job_id, bool) or job_id <= 0 or job_id in seen:
            raise ValueError(f"GitHub jobs[{index}] has an invalid or duplicate id")
        seen.add(job_id)
        if _required_text(job, "status") != "completed" or _required_text(job, "conclusion") != "success":
            raise ValueError(f"GitHub job {job_id} did not complete successfully")
        job_completed = _required_text(job, "completed_at")
        if _utc(job_completed, f"jobs[{index}].completed_at") < _utc(started, "run_started_at"):
            raise ValueError(f"GitHub job {job_id} completed before the workflow started")
        job_completion_times.append(job_completed)
        normalized_jobs.append({
            "job_id": job_id,
            "name": _required_text(job, "name"),
            "conclusion": "success",
        })

    completed = max(job_completion_times, key=lambda value: _utc(value, "job.completed_at"))
    if _utc(run_updated, "run.updated_at") < _utc(completed, "job.completed_at"):
        raise ValueError("GitHub workflow update timestamp precedes job completion")

    artifacts = artifacts_response.get("artifacts")
    if not isinstance(artifacts, Sequence) or isinstance(artifacts, (str, bytes)):
        raise ValueError("GitHub artifacts response must contain an artifacts array")
    matches = [item for item in artifacts if isinstance(item, Mapping) and item.get("name") == artifact_name]
    if len(matches) != 1:
        raise ValueError("exactly one matching GitHub Actions artifact is required")
    artifact = matches[0]
    if artifact.get("expired") is not False:
        raise ValueError("GitHub Actions artifact is expired or expiry status is missing")
    artifact_id = artifact.get("id")
    if not isinstance(artifact_id, int) or isinstance(artifact_id, bool) or artifact_id <= 0:
        raise ValueError("GitHub Actions artifact id is invalid")
    digest_match = _SHA256.fullmatch(_required_text(artifact, "digest"))
    if digest_match is None:
        raise ValueError("GitHub Actions artifact digest must be a SHA-256 digest")
    archive_digest = digest_match.group(1)
    observed_archive_digest = hashlib.sha256(artifact_archive_bytes).hexdigest()
    if observed_archive_digest != archive_digest:
        raise ValueError("downloaded artifact archive bytes do not match GitHub artifact digest")
    try:
        with zipfile.ZipFile(io.BytesIO(artifact_archive_bytes)) as archive:
            matching = [item for item in archive.infolist() if item.filename == artifact_member_path]
            if len(matching) != 1:
                raise ValueError("exactly one requested model file must exist in artifact archive")
            member = matching[0]
            mode = member.external_attr >> 16
            if stat.S_ISLNK(mode) or member.is_dir() or member.flag_bits & 0x1:
                raise ValueError("requested artifact member must be a regular, unencrypted file")
            if member.file_size > 268435456:
                raise ValueError("model artifact member exceeds 256 MiB safety limit")
            model_bytes = archive.read(member)
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise ValueError("downloaded GitHub artifact is not a readable ZIP archive") from exc
    artifact_digest = hashlib.sha256(model_bytes).hexdigest()
    if artifact_digest != training_attestation.get("model_artifact_fingerprint"):
        raise ValueError("extracted model bytes do not match MODEL-36 artifact fingerprint")

    archive_url = _required_text(artifact, "archive_download_url")
    run_url = _required_text(run, "html_url")
    evidence = {
        "schema": "omegaplus-training-execution-evidence-v1",
        "provider": "github-actions",
        "provider_run_id": str(run_id),
        "provider_run_url": run_url,
        "repository": expected_repository,
        "commit_sha": commit_sha,
        "workflow_path": workflow_path,
        "run_conclusion": "success",
        "run_started_at_utc": started,
        "run_completed_at_utc": completed,
        "jobs": normalized_jobs,
        "artifact_uri": archive_url,
        "artifact_version": str(artifact_id),
        "artifact_sha256": artifact_digest,
        "training_attestation_fingerprint": training_attestation.get("attestation_fingerprint"),
        "recorded_at_utc": recorded_at_utc,
    }
    report = validate_execution_evidence(
        evidence,
        training_attestation=training_attestation,
        expected_repository=expected_repository,
    )
    report["provider_snapshot_shape_validated"] = True
    report["provider"] = "github-actions"
    report["github_run_id"] = run_id
    report["github_artifact_id"] = artifact_id
    report["provider_response_authenticated"] = False
    report["artifact_bytes_fetched_or_hashed_here"] = True
    report["github_archive_sha256_verified"] = True
    report["model_member_sha256_verified"] = True
    report["artifact_member_path"] = artifact_member_path
    report["limitations"] = [
        "The adapter validates supplied GitHub REST JSON shapes; it does not itself make or authenticate the HTTP requests.",
        "The supplied archive bytes are hashed and the selected model member is extracted and hashed; callers must still obtain those bytes from the intended GitHub download endpoint.",
        "GitHub Actions job success does not prove the workflow executed the declared training code or avoided holdout data.",
        "The adapter does not verify workflow file contents, action pinning, runner integrity, or artifact retention immutability.",
    ]
    return report

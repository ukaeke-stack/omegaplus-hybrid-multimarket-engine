"""Bind model artifacts to audited training-run provenance.

This validator checks a caller-supplied run attestation against verified
training data and MODEL-35 feature-audit evidence. It does not authenticate
the CI/training provider or independently inspect the produced artifact.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json


_SCHEMA = "omegaplus-training-run-attestation-v1"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _timestamp(value, field):
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return parsed.astimezone(timezone.utc)


def _sha256(value, field):
    if not isinstance(value, str) or len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
        raise ValueError(f"{field} must be a lowercase SHA-256 fingerprint")
    return value


def _verify_feature_audit(report, training_manifest, holdout_manifest):
    if not isinstance(report, Mapping):
        raise ValueError("feature_audit_report must be a mapping")
    data = dict(report)
    fingerprint = data.get("report_fingerprint")
    _sha256(fingerprint, "feature_audit_report.report_fingerprint")
    if data.get("schema") != "omegaplus-point-in-time-feature-audit-v1":
        raise ValueError("unsupported point-in-time feature audit schema")
    if data.get("training_manifest_fingerprint") != training_manifest["manifest_fingerprint"]:
        raise ValueError("feature audit does not bind the training manifest")
    if data.get("holdout_manifest_fingerprint") != holdout_manifest["manifest_fingerprint"]:
        raise ValueError("feature audit does not bind the holdout manifest")
    payload = {key: value for key, value in data.items() if key not in {"report_id", "report_fingerprint"}}
    calculated = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    if calculated != fingerprint or data.get("report_id") != "pitfeature_" + fingerprint[:24]:
        raise ValueError("feature audit fingerprint is invalid")
    required_flags = (
        "training_holdout_fixture_overlap",
        "all_training_features_available_by_cutoff",
        "all_forecast_features_available_at_generation",
        "all_forecasts_generated_before_kickoff",
    )
    if any(data.get(flag) is not expected for flag, expected in (
        ("training_holdout_fixture_overlap", False),
        ("all_training_features_available_by_cutoff", True),
        ("all_forecast_features_available_at_generation", True),
        ("all_forecasts_generated_before_kickoff", True),
    )):
        raise ValueError("feature audit has failed temporal or partition controls")
    return fingerprint


def validate_training_run_attestation(
    attestation: Mapping,
    *,
    training_manifest: Mapping,
    holdout_manifest: Mapping,
    feature_audit_report: Mapping,
) -> dict:
    """Verify run identity, code/config/artifact hashes and train-only scope."""
    from .dataset_provenance import verify_dataset_manifest

    if not isinstance(training_manifest, Mapping) or not verify_dataset_manifest(training_manifest):
        raise ValueError("training dataset manifest is invalid")
    if not isinstance(holdout_manifest, Mapping) or not verify_dataset_manifest(holdout_manifest):
        raise ValueError("holdout dataset manifest is invalid")
    if training_manifest["metadata"]["dataset_role"] != "train":
        raise ValueError("training manifest must have dataset_role=train")
    if holdout_manifest["metadata"]["dataset_role"] != "holdout":
        raise ValueError("holdout manifest must have dataset_role=holdout")
    if not isinstance(attestation, Mapping):
        raise ValueError("attestation must be a mapping")

    expected = {
        "schema", "training_run_id", "provider", "provider_run_id",
        "source_commit_sha", "training_config_fingerprint",
        "training_manifest_fingerprint", "feature_audit_fingerprint",
        "model_artifact_fingerprint", "input_partition_roles",
        "training_cutoff_utc", "training_started_at_utc",
        "training_completed_at_utc", "artifact_created_at_utc",
        "recorded_at_utc",
    }
    data = dict(attestation)
    if set(data) != expected:
        raise ValueError("attestation does not match exact schema")
    if data["schema"] != _SCHEMA:
        raise ValueError("unsupported training run attestation schema")
    for field in ("training_run_id", "provider", "provider_run_id"):
        value = data[field]
        if not isinstance(value, str) or not value.strip() or len(value) > 300:
            raise ValueError(f"{field} must be a non-empty string")
    for field in ("source_commit_sha", "training_config_fingerprint", "training_manifest_fingerprint",
                  "feature_audit_fingerprint", "model_artifact_fingerprint"):
        _sha256(data[field], field)

    if data["training_manifest_fingerprint"] != training_manifest["manifest_fingerprint"]:
        raise ValueError("training manifest fingerprint mismatch")
    audit_fingerprint = _verify_feature_audit(feature_audit_report, training_manifest, holdout_manifest)
    if data["feature_audit_fingerprint"] != audit_fingerprint:
        raise ValueError("feature audit fingerprint mismatch")

    roles = data["input_partition_roles"]
    if not isinstance(roles, Sequence) or isinstance(roles, (str, bytes)) or list(roles) != ["train"]:
        raise ValueError("training run input_partition_roles must be exactly ['train']")

    cutoff = _timestamp(data["training_cutoff_utc"], "training_cutoff_utc")
    started = _timestamp(data["training_started_at_utc"], "training_started_at_utc")
    completed = _timestamp(data["training_completed_at_utc"], "training_completed_at_utc")
    artifact_created = _timestamp(data["artifact_created_at_utc"], "artifact_created_at_utc")
    recorded = _timestamp(data["recorded_at_utc"], "recorded_at_utc")
    train_meta = training_manifest["metadata"]
    hold_meta = holdout_manifest["metadata"]
    manifest_created = _timestamp(train_meta["created_at_utc"], "training manifest creation")
    settlement_cutoff = _timestamp(train_meta["settlement_cutoff_utc"], "training settlement cutoff")
    holdout_start = _timestamp(hold_meta["window_start_utc"], "holdout window start")
    if settlement_cutoff > cutoff or _timestamp(train_meta["window_end_utc"], "training window end") > cutoff:
        raise ValueError("training manifest extends beyond training cutoff")
    if cutoff >= holdout_start:
        raise ValueError("training cutoff must precede holdout window")
    if started < manifest_created or started < cutoff:
        raise ValueError("training run started before training data were finalized")
    if completed < started:
        raise ValueError("training completion precedes training start")
    if artifact_created < completed or recorded < artifact_created:
        raise ValueError("artifact/attestation timestamps are out of order")

    payload = {
        "schema": _SCHEMA,
        "training_run_id": data["training_run_id"].strip(),
        "provider": data["provider"].strip(),
        "provider_run_id": data["provider_run_id"].strip(),
        "source_commit_sha": data["source_commit_sha"],
        "training_config_fingerprint": data["training_config_fingerprint"],
        "training_manifest_fingerprint": training_manifest["manifest_fingerprint"],
        "feature_audit_fingerprint": audit_fingerprint,
        "model_artifact_fingerprint": data["model_artifact_fingerprint"],
        "input_partition_roles": ["train"],
        "training_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "training_started_at_utc": started.isoformat().replace("+00:00", "Z"),
        "training_completed_at_utc": completed.isoformat().replace("+00:00", "Z"),
        "artifact_created_at_utc": artifact_created.isoformat().replace("+00:00", "Z"),
        "recorded_at_utc": recorded.isoformat().replace("+00:00", "Z"),
        "train_holdout_manifest_binding_verified": True,
        "feature_audit_binding_verified": True,
        "declared_training_inputs_train_only": True,
        "provider_attestation_authenticated": False,
        "artifact_bytes_independently_verified": False,
        "training_pipeline_independently_inspected": False,
        "research_only": True,
        "champion_selection_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "Provider and run identifiers are caller-supplied and are not authenticated against the training platform.",
            "The source commit, configuration, and model artifact hashes are declarations; this validator does not fetch or hash those bytes.",
            "The declared train-only input role does not prove that the executed pipeline did not read validation or holdout data.",
            "Feature audit timestamps and source references remain caller-attested.",
        ],
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return {**payload, "attestation_id": "trainrun_" + fingerprint[:24], "attestation_fingerprint": fingerprint}

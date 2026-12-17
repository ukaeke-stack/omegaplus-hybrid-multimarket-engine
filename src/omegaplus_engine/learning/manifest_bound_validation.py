"""Bind retraining evaluation evidence to verified dataset provenance manifests.

This adapter checks content-addressed manifests and exact dataset roles before
passing caller-supplied statistical evidence to the MODEL-24 validation gate.
It does not independently authenticate sources or calculate statistics.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
import hashlib
import json

from .dataset_provenance import verify_dataset_manifest
from .retraining_validation import validate_retraining_evidence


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


def validate_manifest_bound_retraining_evidence(
    evidence: Mapping,
    *,
    baseline_training_manifest: Mapping,
    candidate_training_manifest: Mapping,
    holdout_manifest: Mapping,
    minimum_sample_size: int = 100,
    maximum_p_value: float = 0.05,
    minimum_improvement: float = 0.0,
) -> dict:
    """Validate MODEL-24 evidence only when all three dataset manifests bind exactly."""
    manifests = {
        "baseline_training": baseline_training_manifest,
        "candidate_training": candidate_training_manifest,
        "holdout": holdout_manifest,
    }
    for name, manifest in manifests.items():
        if not isinstance(manifest, Mapping) or not verify_dataset_manifest(manifest):
            raise ValueError(f"{name} dataset manifest is invalid")

    roles = {
        "baseline_training": "train",
        "candidate_training": "train",
        "holdout": "holdout",
    }
    for name, expected_role in roles.items():
        if manifest_role := manifests[name]["metadata"].get("dataset_role") != expected_role:
            raise ValueError(f"{name} manifest must have dataset_role={expected_role}")

    if not isinstance(evidence, Mapping):
        raise ValueError("evidence must be a mapping")
    data = dict(evidence)
    baseline = baseline_training_manifest
    candidate = candidate_training_manifest
    holdout = holdout_manifest

    expected_fingerprints = {
        "baseline_training_data_fingerprint": baseline["manifest_fingerprint"],
        "candidate_training_data_fingerprint": candidate["manifest_fingerprint"],
        "holdout_dataset_fingerprint": holdout["manifest_fingerprint"],
    }
    for field, expected in expected_fingerprints.items():
        if data.get(field) != expected:
            raise ValueError(f"{field} does not match its verified dataset manifest")

    training_cutoff = _timestamp(data.get("training_cutoff_utc"), "training_cutoff_utc")
    holdout_start = _timestamp(data.get("holdout_start_utc"), "holdout_start_utc")
    holdout_end = _timestamp(data.get("holdout_end_utc"), "holdout_end_utc")

    for name, manifest in (("baseline_training", baseline), ("candidate_training", candidate)):
        metadata = manifest["metadata"]
        cutoff = _timestamp(metadata["settlement_cutoff_utc"], f"{name}.settlement_cutoff_utc")
        window_end = _timestamp(metadata["window_end_utc"], f"{name}.window_end_utc")
        if cutoff > training_cutoff or window_end > training_cutoff:
            raise ValueError(f"{name} manifest contains data beyond the declared training cutoff")

    holdout_metadata = holdout["metadata"]
    if _timestamp(holdout_metadata["window_start_utc"], "holdout.window_start_utc") != holdout_start:
        raise ValueError("holdout manifest start does not match evaluation evidence")
    if _timestamp(holdout_metadata["window_end_utc"], "holdout.window_end_utc") != holdout_end:
        raise ValueError("holdout manifest end does not match evaluation evidence")
    if training_cutoff >= holdout_start:
        raise ValueError("training cutoff must precede the holdout manifest window")

    report = validate_retraining_evidence(
        data,
        minimum_sample_size=minimum_sample_size,
        maximum_p_value=maximum_p_value,
        minimum_improvement=minimum_improvement,
    )
    bound = {
        **{key: value for key, value in report.items() if key not in {"report_id", "report_fingerprint"}},
        "dataset_manifests_verified": True,
        "dataset_manifest_fingerprints": {
            name: manifest["manifest_fingerprint"] for name, manifest in manifests.items()
        },
        "manifest_binding_schema": "omegaplus-retraining-manifest-binding-v1",
    }
    fingerprint = hashlib.sha256(_canonical(bound).encode("utf-8")).hexdigest()
    return {
        **bound,
        "report_id": "retrainval_" + fingerprint[:24],
        "report_fingerprint": fingerprint,
    }

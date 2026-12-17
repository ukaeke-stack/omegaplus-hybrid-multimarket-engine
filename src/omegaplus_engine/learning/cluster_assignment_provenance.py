"""Content-addressed provenance contract for Over 2.5 evaluation clusters.

The artifact makes assignment method and declared source/access context
reproducible. A valid fingerprint proves integrity only; it does not
independently authenticate the source or establish cluster independence.
"""
from __future__ import annotations

from collections.abc import Mapping, Set
from datetime import datetime
import hashlib
import json

_SCHEMA = "omegaplus-cluster-assignment-provenance-v1"
_FIELDS = {
    "schema", "metadata", "assignment_count", "assignments",
    "assignment_fingerprint",
}
_META_FIELDS = {
    "assignment_id", "assignment_method", "method_version",
    "source_reference", "access_basis", "created_at_utc",
}


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _nonempty(value: object, field: str, maximum: int = 500) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f"{field} must be a non-empty string of at most {maximum} characters")
    return value.strip()


def _timestamp(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("created_at_utc must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError("created_at_utc must be a timezone-aware ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("created_at_utc must be a timezone-aware ISO-8601 timestamp")
    return parsed.isoformat().replace("+00:00", "Z")


def build_cluster_assignment_artifact(
    metadata: Mapping, assignments: Mapping[str, str]
) -> dict:
    """Build a deterministic artifact binding fixture IDs to declared clusters."""
    if not isinstance(metadata, Mapping) or set(metadata) != _META_FIELDS:
        raise ValueError("metadata does not match the exact cluster provenance schema")
    if not isinstance(assignments, Mapping) or not assignments:
        raise ValueError("assignments must be a non-empty fixture-to-cluster mapping")

    normalized_metadata = {
        "assignment_id": _nonempty(metadata["assignment_id"], "assignment_id"),
        "assignment_method": _nonempty(metadata["assignment_method"], "assignment_method"),
        "method_version": _nonempty(metadata["method_version"], "method_version"),
        "source_reference": _nonempty(metadata["source_reference"], "source_reference"),
        "access_basis": _nonempty(metadata["access_basis"], "access_basis"),
        "created_at_utc": _timestamp(metadata["created_at_utc"]),
    }
    normalized = {}
    for fixture_id, cluster_id in assignments.items():
        fixture = _nonempty(fixture_id, "fixture_id")
        cluster = _nonempty(cluster_id, f"assignments[{fixture}]")
        if fixture in normalized:
            raise ValueError(f"duplicate normalized fixture_id: {fixture}")
        normalized[fixture] = cluster
    ordered = dict(sorted(normalized.items()))
    payload = {
        "schema": _SCHEMA,
        "metadata": normalized_metadata,
        "assignment_count": len(ordered),
        "assignments": ordered,
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return {**payload, "assignment_fingerprint": fingerprint}


def verify_cluster_assignment_artifact(
    artifact: Mapping, expected_fixture_ids: Set[str] | None = None
) -> bool:
    """Verify artifact integrity and, optionally, exact holdout fixture coverage."""
    if not isinstance(artifact, Mapping) or set(artifact) != _FIELDS:
        raise ValueError("cluster assignment artifact does not match the exact schema")
    if artifact.get("schema") != _SCHEMA:
        raise ValueError("unsupported cluster assignment artifact schema")
    rebuilt = build_cluster_assignment_artifact(
        artifact.get("metadata"), artifact.get("assignments")
    )
    if type(artifact.get("assignment_count")) is not int or artifact["assignment_count"] != rebuilt["assignment_count"]:
        raise ValueError("cluster assignment count mismatch")
    if artifact.get("assignment_fingerprint") != rebuilt["assignment_fingerprint"]:
        raise ValueError("cluster assignment fingerprint mismatch")
    if dict(artifact) != rebuilt:
        raise ValueError("cluster assignment artifact is not in canonical normalized form")
    if expected_fixture_ids is not None:
        if not isinstance(expected_fixture_ids, Set):
            raise ValueError("expected_fixture_ids must be a set")
        expected = {_nonempty(item, "expected_fixture_id") for item in expected_fixture_ids}
        if set(rebuilt["assignments"]) != expected:
            raise ValueError("cluster assignments must cover exactly the expected fixture IDs")
    return True

"""Create-only, integrity-checked persistence for verified training snapshots.

The artifact is a single JSON document so records and provenance are committed
atomically as one filesystem entry. This is tamper-evident, not signed storage.
"""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
from dataclasses import asdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

from omegaplus_engine.data.schema_v2 import (
    CanonicalMatchV2,
    canonical_v2_sha256,
)
from omegaplus_engine.data.verified_dataset import VerifiedDatasetSnapshot

ARTIFACT_VERSION = "omegaplus-verified-dataset-artifact-v2"
LEGACY_ARTIFACT_VERSION = "omegaplus-verified-dataset-artifact-v1"


def _manifest_sha256(manifest: dict[str, Any]) -> str:
    canonical = json.dumps(manifest, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _record_to_json(record: CanonicalMatchV2) -> dict[str, Any]:
    value = asdict(record)
    value["match_date"] = record.match_date.isoformat()
    value["kickoff_utc"] = record.kickoff_utc.isoformat() if record.kickoff_utc else None
    value["retrieved_at_utc"] = record.retrieved_at_utc.isoformat()
    return value


def _record_from_json(value: dict[str, Any]) -> CanonicalMatchV2:
    if not isinstance(value, dict):
        raise ValueError("snapshot record must be an object")
    for field in ("home_goals", "away_goals"):
        score = value.get(field)
        if isinstance(score, bool) or not isinstance(score, int) or score < 0:
            raise ValueError(f"snapshot {field} must be a non-negative integer")
    required_text = (
        "match_id", "competition_id", "competition_name", "country", "season",
        "date_precision", "home_team", "away_team", "source", "upstream_source",
        "upstream_source_url", "upstream_licence", "match_date", "retrieved_at_utc",
    )
    if any(not isinstance(value.get(field), str) for field in required_text):
        raise ValueError("snapshot record has missing or invalid field types")
    if value.get("round") is not None and not isinstance(value["round"], str):
        raise ValueError("snapshot round must be a string or null")
    if value.get("kickoff_utc") is not None and not isinstance(value["kickoff_utc"], str):
        raise ValueError("snapshot kickoff timestamp must be a string or null")
    return CanonicalMatchV2(
        match_id=value["match_id"],
        competition_id=value["competition_id"],
        competition_name=value["competition_name"],
        country=value["country"],
        season=value["season"],
        round=value.get("round"),
        match_date=date.fromisoformat(value["match_date"]),
        kickoff_utc=datetime.fromisoformat(value["kickoff_utc"]) if value["kickoff_utc"] else None,
        date_precision=value["date_precision"],
        home_team=value["home_team"],
        away_team=value["away_team"],
        home_goals=int(value["home_goals"]),
        away_goals=int(value["away_goals"]),
        source=value["source"],
        retrieved_at_utc=datetime.fromisoformat(value["retrieved_at_utc"]),
        upstream_source=value["upstream_source"],
        upstream_source_url=value["upstream_source_url"],
        upstream_licence=value["upstream_licence"],
    )


def _validate_canonical_record_order(records: tuple[CanonicalMatchV2, ...]) -> None:
    identifiers = [record.match_id for record in records]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("snapshot contains duplicate match identifiers")
    expected = tuple(sorted(records, key=lambda row: (row.kickoff_utc, row.source, row.match_id)))
    if records != expected:
        raise ValueError("snapshot records are not in canonical kickoff order")


def persist_verified_snapshot(
    snapshot: VerifiedDatasetSnapshot,
    path: str | Path,
    *,
    approval_references: dict[str, str],
) -> Path:
    """Persist a verified snapshot without overwriting an existing artifact.

    Approval references are caller-supplied document/version identifiers; this
    function does not infer or certify legal permission.
    """
    if not snapshot.records or isinstance(snapshot.record_count, bool) or snapshot.record_count != len(snapshot.records):
        raise ValueError("snapshot record count is inconsistent")
    _validate_canonical_record_order(snapshot.records)
    actual_sources = tuple(sorted({row.source for row in snapshot.records}))
    if snapshot.source_ids != actual_sources:
        raise ValueError("snapshot source identifiers do not match records")
    if not isinstance(snapshot.schema_version, str) or snapshot.schema_version != "verified-training-snapshot-v1":
        raise ValueError("unsupported verified snapshot schema version")
    try:
        created = datetime.fromisoformat(snapshot.created_at_utc.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("snapshot creation timestamp is invalid") from exc
    if created.tzinfo is None or created.utcoffset() is None:
        raise ValueError("snapshot creation timestamp must include a timezone")
    if (
        not isinstance(snapshot.reconciliation_reference_source, str)
        or not snapshot.reconciliation_reference_source.strip()
        or not snapshot.reconciliation_sources
        or len(snapshot.reconciliation_sources) != len(set(snapshot.reconciliation_sources))
        or snapshot.reconciliation_reference_source not in snapshot.reconciliation_sources
        or not set(snapshot.source_ids).issubset(snapshot.reconciliation_sources)
    ):
        raise ValueError("snapshot reconciliation provenance is inconsistent")
    if canonical_v2_sha256(snapshot.records) != snapshot.content_sha256:
        raise ValueError("snapshot content digest does not match records")
    if not isinstance(approval_references, dict) or set(approval_references) != set(snapshot.source_ids):
        raise ValueError("each source requires an explicit approval reference")
    if any(not isinstance(v, str) or not v.strip() for v in approval_references.values()):
        raise ValueError("approval references must be non-empty strings")

    payload = {
        "artifact_version": ARTIFACT_VERSION,
        "manifest": {
            "schema_version": snapshot.schema_version,
            "created_at_utc": snapshot.created_at_utc,
            "record_count": snapshot.record_count,
            "source_ids": list(snapshot.source_ids),
            "source_approval_references": {
                key: approval_references[key] for key in sorted(approval_references)
            },
            "content_sha256": snapshot.content_sha256,
            "reconciliation_reference_source": snapshot.reconciliation_reference_source,
            "reconciliation_sources": list(snapshot.reconciliation_sources),
        },
        "records": [_record_to_json(row) for row in snapshot.records],
    }
    payload["manifest_sha256"] = _manifest_sha256(payload["manifest"])
    encoded = (json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False) + "\n").encode("utf-8")
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(prefix=".omegaplus-snapshot-", dir=destination.parent)
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        # Hard-link creation is atomic and fails if destination already exists.
        try:
            os.link(temporary, destination)
        except FileExistsError:
            raise FileExistsError(f"refusing to overwrite immutable snapshot: {destination}") from None
        directory_fd = os.open(destination.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        temporary.unlink(missing_ok=True)
    return destination


def load_verified_snapshot(path: str | Path) -> tuple[VerifiedDatasetSnapshot, dict[str, str]]:
    """Load and fully verify a persisted snapshot; reject altered/incomplete data."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("unable to read valid verified snapshot JSON") from exc
    if not isinstance(payload, dict) or payload.get("artifact_version") not in {ARTIFACT_VERSION, LEGACY_ARTIFACT_VERSION}:
        raise ValueError("unsupported or missing snapshot artifact version")
    manifest = payload.get("manifest")
    raw_records = payload.get("records")
    expected_manifest_digest = payload.get("manifest_sha256")
    if not isinstance(manifest, dict):
        raise ValueError("snapshot manifest is missing or malformed")
    if payload["artifact_version"] == ARTIFACT_VERSION:
        if not isinstance(expected_manifest_digest, str):
            raise ValueError("snapshot manifest checksum is missing or malformed")
        if _manifest_sha256(manifest) != expected_manifest_digest:
            raise ValueError("snapshot manifest checksum verification failed")
    if not isinstance(manifest, dict) or not isinstance(raw_records, list) or not raw_records:
        raise ValueError("snapshot artifact is incomplete")
    try:
        records = tuple(_record_from_json(row) for row in raw_records)
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError(f"snapshot contains an invalid record: {exc}") from exc
    _validate_canonical_record_order(records)
    source_ids = tuple(sorted({row.source for row in records}))
    if isinstance(manifest.get("record_count"), bool) or manifest.get("record_count") != len(records):
        raise ValueError("snapshot record count verification failed")
    if tuple(manifest.get("source_ids", ())) != source_ids:
        raise ValueError("snapshot source provenance verification failed")
    approvals = manifest.get("source_approval_references")
    if (
        not isinstance(approvals, dict) or set(approvals) != set(source_ids)
        or any(not isinstance(key, str) or not key.strip() for key in approvals)
        or any(not isinstance(value, str) or not value.strip() for value in approvals.values())
    ):
        raise ValueError("snapshot approval provenance is incomplete")
    if manifest.get("schema_version") != "verified-training-snapshot-v1":
        raise ValueError("unsupported verified snapshot schema version")
    created_at = manifest.get("created_at_utc")
    try:
        created = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except (AttributeError, TypeError, ValueError) as exc:
        raise ValueError("snapshot creation timestamp is invalid") from exc
    if created.tzinfo is None or created.utcoffset() is None:
        raise ValueError("snapshot creation timestamp must include a timezone")
    reconciliation_source = manifest.get("reconciliation_reference_source")
    reconciliation_sources = manifest.get("reconciliation_sources")
    if (
        not isinstance(reconciliation_source, str) or not reconciliation_source.strip()
        or not isinstance(reconciliation_sources, list) or not reconciliation_sources
        or any(not isinstance(source, str) or not source.strip() for source in reconciliation_sources)
        or len(reconciliation_sources) != len(set(reconciliation_sources))
        or reconciliation_source not in reconciliation_sources
        or not set(source_ids).issubset(reconciliation_sources)
    ):
        raise ValueError("snapshot reconciliation provenance is inconsistent")
    digest = canonical_v2_sha256(records)
    if digest != manifest.get("content_sha256"):
        raise ValueError("snapshot content digest verification failed")
    snapshot = VerifiedDatasetSnapshot(
        schema_version=manifest["schema_version"],
        created_at_utc=manifest["created_at_utc"],
        records=records,
        record_count=len(records),
        source_ids=source_ids,
        content_sha256=digest,
        reconciliation_reference_source=manifest["reconciliation_reference_source"],
        reconciliation_sources=tuple(manifest["reconciliation_sources"]),
    )
    return snapshot, dict(approvals)

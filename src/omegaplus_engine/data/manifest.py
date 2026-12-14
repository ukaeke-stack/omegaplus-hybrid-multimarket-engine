"""Reproducible provenance manifests and integrity verification."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.quality import audit_dataset

SCHEMA_VERSION = "canonical-match-v1"


def sha256_file(path: str | Path) -> str:
    """Return the SHA-256 digest of a source file without loading it all into memory."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def canonical_records_sha256(records: list[MatchRecord]) -> str:
    """Hash normalized record values in stable match-ID order."""
    rows = []
    for record in sorted(records, key=lambda item: item.match_id):
        rows.append({
            "match_id": record.match_id,
            "kickoff_utc": record.kickoff_utc.isoformat(),
            "competition": record.competition,
            "home_team": record.home_team,
            "away_team": record.away_team,
            "home_goals": record.home_goals,
            "away_goals": record.away_goals,
            "source": record.source,
            "retrieved_at_utc": record.retrieved_at_utc.isoformat(),
        })
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def build_import_manifest(
    source_path: str | Path,
    records: list[MatchRecord],
    *,
    source_id: str,
    ingested_at_utc: datetime | None = None,
) -> dict:
    """Build provenance metadata; no credentials or licensing claims are recorded."""
    if not source_id or not source_id.strip():
        raise ValueError("source_id must be a non-empty registered source identifier")
    ingested = ingested_at_utc or datetime.now(timezone.utc)
    if ingested.tzinfo is None or ingested.utcoffset() is None:
        raise ValueError("ingested_at_utc must include a timezone")
    ingested = ingested.astimezone(timezone.utc)
    report = audit_dataset(records)
    return {
        "manifest_version": 1,
        "schema_version": SCHEMA_VERSION,
        "source_id": source_id.strip(),
        "source_file": Path(source_path).name,
        "source_sha256": sha256_file(source_path),
        "canonical_records_sha256": canonical_records_sha256(records),
        "ingested_at_utc": ingested.isoformat().replace("+00:00", "Z"),
        "row_count": report.row_count,
        "unique_match_ids": report.unique_match_ids,
        "earliest_kickoff_utc": (
            report.earliest_kickoff.isoformat().replace("+00:00", "Z")
            if report.earliest_kickoff else None
        ),
        "latest_kickoff_utc": (
            report.latest_kickoff.isoformat().replace("+00:00", "Z")
            if report.latest_kickoff else None
        ),
        "quality": {
            "duplicate_fixture_groups": report.duplicate_fixture_groups,
            "conflicting_fixture_groups": report.conflicting_fixture_groups,
            "competition_count": report.competition_count,
            "team_count": report.team_count,
            "source_counts": report.source_counts,
            "competition_counts": report.competition_counts,
            "over_2_5_count": report.over_2_5_count,
            "over_2_5_rate": report.over_2_5_rate,
        },
    }


def verify_import_manifest(
    manifest: dict,
    source_path: str | Path,
    records: list[MatchRecord],
    *,
    expected_source_id: str | None = None,
) -> None:
    """Raise ValueError if source bytes, normalized rows, or identity have changed."""
    if manifest.get("manifest_version") != 1:
        raise ValueError("unsupported manifest_version")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise ValueError("manifest schema_version does not match")
    if expected_source_id is not None and manifest.get("source_id") != expected_source_id:
        raise ValueError("manifest source_id does not match expected source")
    if manifest.get("source_sha256") != sha256_file(source_path):
        raise ValueError("source file SHA-256 does not match manifest")
    if manifest.get("row_count") != len(records):
        raise ValueError("record row_count does not match manifest")
    if manifest.get("canonical_records_sha256") != canonical_records_sha256(records):
        raise ValueError("canonical record SHA-256 does not match manifest")


def verify_reconciliation_manifest(
    manifest: dict,
    records: list[MatchRecord],
) -> None:
    """Validate the internal integrity and record linkage of reconciliation metadata.

    This verifies consistency, not reviewer identity or the truth of an approval.
    Those guarantees belong to the authenticated review service and immutable
    decision registry.
    """
    reconciliation = manifest.get("reconciliation")
    if not isinstance(reconciliation, dict):
        raise ValueError("reconciliation metadata is missing or malformed")
    if reconciliation.get("status") != "explicitly_approved_research_snapshot":
        raise ValueError("unsupported reconciliation snapshot status")

    approval = reconciliation.get("approval")
    if not isinstance(approval, dict):
        raise ValueError("reconciliation approval metadata is missing")
    for field in ("approval_id", "approver_subject", "rationale"):
        value = approval.get(field)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"reconciliation approval {field} is invalid")
    try:
        approved_at = datetime.fromisoformat(
            str(approval.get("approved_at_utc", "")).replace("Z", "+00:00")
        )
    except ValueError as exc:
        raise ValueError("reconciliation approval timestamp is invalid") from exc
    if approved_at.tzinfo is None or approved_at.utcoffset() is None:
        raise ValueError("reconciliation approval timestamp must include a timezone")
    if approved_at.utcoffset().total_seconds() != 0:
        raise ValueError("reconciliation approval timestamp must be UTC")

    def _nonnegative_int(field: str) -> int:
        value = reconciliation.get(field)
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ValueError(f"reconciliation {field} must be a non-negative integer")
        return value

    input_count = _nonnegative_int("input_row_count")
    output_count = _nonnegative_int("output_row_count")
    collapsed = _nonnegative_int("agreeing_duplicate_groups_collapsed")
    resolved = _nonnegative_int("conflicting_fixture_groups_resolved")
    if output_count != len(records):
        raise ValueError("reconciliation output_row_count does not match records")
    if input_count < output_count:
        raise ValueError("reconciliation input_row_count cannot be less than output")
    if collapsed + resolved > input_count - output_count:
        raise ValueError("reconciliation group counts exceed removed input rows")

    input_digest = reconciliation.get("input_canonical_records_sha256")
    if not isinstance(input_digest, str) or len(input_digest) != 64:
        raise ValueError("reconciliation input fingerprint is invalid")
    try:
        int(input_digest, 16)
    except ValueError as exc:
        raise ValueError("reconciliation input fingerprint is invalid") from exc

    decision_ids = reconciliation.get("applied_decision_ids")
    decisions = reconciliation.get("applied_decisions")
    if not isinstance(decision_ids, list) or not all(
        isinstance(item, str) and item.strip() for item in decision_ids
    ):
        raise ValueError("reconciliation applied_decision_ids is invalid")
    if len(decision_ids) != len(set(decision_ids)):
        raise ValueError("reconciliation decision IDs must be unique")
    if len(decision_ids) != resolved:
        raise ValueError("reconciliation decision count does not match resolved groups")
    if not isinstance(decisions, list) or len(decisions) != len(decision_ids):
        raise ValueError("reconciliation applied decision details are incomplete")
    details_by_id = {}
    output_match_ids = {record.match_id for record in records}
    for decision in decisions:
        if not isinstance(decision, dict):
            raise ValueError("reconciliation decision detail is malformed")
        decision_id = decision.get("decision_id")
        if not isinstance(decision_id, str) or decision_id in details_by_id:
            raise ValueError("reconciliation decision detail ID is invalid or duplicated")
        for field in (
            "competition", "home_team", "away_team", "selected_match_id",
            "reviewer_subject", "rationale", "kickoff_utc", "decided_at_utc",
        ):
            value = decision.get(field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"reconciliation decision {field} is invalid")
        if decision["selected_match_id"] not in output_match_ids:
            raise ValueError("reconciliation selected match is absent from output records")
        try:
            decided_at = datetime.fromisoformat(
                decision["decided_at_utc"].replace("Z", "+00:00")
            )
        except ValueError as exc:
            raise ValueError("reconciliation decision timestamp is invalid") from exc
        if decided_at.tzinfo is None or decided_at.utcoffset() is None:
            raise ValueError("reconciliation decision timestamp must include a timezone")
        if decided_at.utcoffset().total_seconds() != 0:
            raise ValueError("reconciliation decision timestamp must be UTC")
        if decided_at > approved_at:
            raise ValueError("reconciliation approval predates an applied decision")
        details_by_id[decision_id] = decision
    if set(details_by_id) != set(decision_ids):
        raise ValueError("reconciliation decision IDs do not match decision details")


def write_import_manifest(manifest: dict, path: str | Path) -> Path:
    """Write a stable, human-readable JSON manifest."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + chr(10),
        encoding="utf-8",
    )
    return destination

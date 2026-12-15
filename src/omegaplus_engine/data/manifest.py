"""Reproducible provenance manifests and integrity verification."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.quality import audit_dataset
from omegaplus_engine.data.result_availability_evidence import ResultAvailabilityEvidence
from omegaplus_engine.data.result_availability_ledger import canonical_evidence_ledger_sha256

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
            "result_available_at_utc": (
                record.result_available_at_utc.isoformat()
                if record.result_available_at_utc else None
            ),
            "result_availability_evidence_ids": list(record.result_availability_evidence_ids),
        })
    payload = json.dumps(rows, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()



def _validate_availability_lineage(records, availability_evidence) -> None:
    """Require every referenced availability timestamp to resolve to accepted evidence."""
    evidence_by_id = {}
    for item in availability_evidence:
        if not isinstance(item, ResultAvailabilityEvidence):
            raise ValueError("availability_evidence must contain ResultAvailabilityEvidence records")
        if item.evidence_id in evidence_by_id:
            raise ValueError(f"duplicate evidence_id in availability ledger: {item.evidence_id}")
        evidence_by_id[item.evidence_id] = item

    for record in records:
        evidence_ids = tuple(record.result_availability_evidence_ids)
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError(f"duplicate availability evidence reference on match {record.match_id}")
        matching_evidence = [
            item for item in availability_evidence if item.match_id == record.match_id
        ]
        if any(item.adjudication_status == "conflict" for item in matching_evidence):
            raise ValueError(
                f"conflicting result-availability evidence for match {record.match_id}"
            )
        accepted_exact_ids = {
            item.evidence_id for item in matching_evidence
            if item.strict_observed_eligibility
        }
        if set(evidence_ids) != accepted_exact_ids:
            raise ValueError(
                f"availability evidence references do not include exactly all accepted "
                f"observations for match {record.match_id}"
            )
        if bool(evidence_ids) != (record.result_available_at_utc is not None):
            raise ValueError(
                f"availability timestamp/evidence references are inconsistent for match {record.match_id}"
            )
        for evidence_id in evidence_ids:
            item = evidence_by_id.get(evidence_id)
            if item is None:
                raise ValueError(f"record references missing availability evidence: {evidence_id}")
            if item.match_id != record.match_id:
                raise ValueError(f"availability evidence {evidence_id} belongs to a different match")
            if not item.strict_observed_eligibility:
                raise ValueError(f"availability evidence {evidence_id} is not accepted exact-publication evidence")
            if item.observed_at_utc != record.result_available_at_utc:
                raise ValueError(
                    f"availability evidence {evidence_id} timestamp does not match match {record.match_id}"
                )


def build_import_manifest(
    source_path: str | Path,
    records: list[MatchRecord],
    *,
    source_id: str,
    ingested_at_utc: datetime | None = None,
    availability_evidence: list[ResultAvailabilityEvidence] | tuple[ResultAvailabilityEvidence, ...] | None = None,
) -> dict:
    """Build provenance metadata; no credentials or licensing claims are recorded."""
    if not source_id or not source_id.strip():
        raise ValueError("source_id must be a non-empty registered source identifier")
    ingested = ingested_at_utc or datetime.now(timezone.utc)
    if ingested.tzinfo is None or ingested.utcoffset() is None:
        raise ValueError("ingested_at_utc must include a timezone")
    ingested = ingested.astimezone(timezone.utc)
    report = audit_dataset(records)
    records_have_lineage = any(
        record.result_available_at_utc is not None
        or bool(record.result_availability_evidence_ids)
        for record in records
    )
    if records_have_lineage and availability_evidence is None:
        raise ValueError(
            "availability evidence ledger is required when records contain availability lineage"
        )
    ledger_summary = {"provided": availability_evidence is not None}
    if availability_evidence is not None:
        _validate_availability_lineage(records, availability_evidence)
        ledger_summary.update({
            "record_count": len(availability_evidence),
            "sha256": canonical_evidence_ledger_sha256(availability_evidence),
        })
    return {
        "manifest_version": 1,
        "schema_version": SCHEMA_VERSION,
        "source_id": source_id.strip(),
        "source_file": Path(source_path).name,
        "source_sha256": sha256_file(source_path),
        "canonical_records_sha256": canonical_records_sha256(records),
        "ingested_at_utc": ingested.isoformat().replace("+00:00", "Z"),
        "row_count": report.row_count,
        "result_availability_evidence_ledger": ledger_summary,
        "result_availability": {
            "records_with_observed_availability": sum(
                record.result_available_at_utc is not None for record in records
            ),
            "records_with_evidence_references": sum(
                bool(record.result_availability_evidence_ids) for record in records
            ),
            "records_without_availability": sum(
                record.result_available_at_utc is None for record in records
            ),
        },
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
    availability_evidence: list[ResultAvailabilityEvidence] | tuple[ResultAvailabilityEvidence, ...] | None = None,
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
    ledger_summary = manifest.get("result_availability_evidence_ledger")
    records_have_lineage = any(
        record.result_available_at_utc is not None
        or bool(record.result_availability_evidence_ids)
        for record in records
    )
    if not isinstance(ledger_summary, dict) or not isinstance(ledger_summary.get("provided"), bool):
        raise ValueError("manifest result-availability evidence ledger summary is missing or malformed")
    if ledger_summary["provided"]:
        if set(ledger_summary) != {"provided", "record_count", "sha256"}:
            raise ValueError("manifest evidence ledger summary contains missing or unknown fields")
        if availability_evidence is None:
            raise ValueError("manifest requires the result-availability evidence ledger")
        if not isinstance(ledger_summary["record_count"], int) or ledger_summary["record_count"] < 0:
            raise ValueError("manifest evidence ledger record_count is invalid")
        if ledger_summary["record_count"] != len(availability_evidence):
            raise ValueError("availability evidence ledger record_count does not match manifest")
        if ledger_summary["sha256"] != canonical_evidence_ledger_sha256(availability_evidence):
            raise ValueError("availability evidence ledger SHA-256 does not match manifest")
        _validate_availability_lineage(records, availability_evidence)
    else:
        if set(ledger_summary) != {"provided"}:
            raise ValueError("manifest evidence ledger summary contains unexpected fields")
        if records_have_lineage:
            raise ValueError("manifest omits required evidence ledger for records with availability lineage")
        if availability_evidence is not None:
            raise ValueError("unexpected availability evidence ledger supplied for manifest")


def write_import_manifest(manifest: dict, path: str | Path) -> Path:
    """Write a stable, human-readable JSON manifest."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(manifest, indent=2, sort_keys=True) + chr(10),
        encoding="utf-8",
    )
    return destination

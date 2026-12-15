"""Deterministic persistence for result-availability evidence metadata.

The ledger stores evidence metadata and references to raw evidence. It does not
store raw source bytes, authenticate sources, or establish licence rights.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Iterable

from omegaplus_engine.data.result_availability_evidence import ResultAvailabilityEvidence

LEDGER_SCHEMA_VERSION = "result-availability-evidence-v2"


def _timestamp(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _record_dict(item: ResultAvailabilityEvidence) -> dict:
    return {
        "evidence_id": item.evidence_id,
        "match_id": item.match_id,
        "source_name": item.source_name,
        "canonical_url": item.canonical_url,
        "observed_at_utc": _timestamp(item.observed_at_utc),
        "timestamp_kind": item.timestamp_kind,
        "retrieved_at_utc": _timestamp(item.retrieved_at_utc),
        "raw_evidence_ref": item.raw_evidence_ref,
        "raw_sha256": item.raw_sha256,
        "parser_version": item.parser_version,
        "licence_basis": item.licence_basis,
        "licence_status": item.licence_status,
        "licence_reference": item.licence_reference,
        "licence_reviewed_by": item.licence_reviewed_by,
        "licence_reviewed_at_utc": (
            _timestamp(item.licence_reviewed_at_utc) if item.licence_reviewed_at_utc else None
        ),
        "adjudication_status": item.adjudication_status,
        "adjudicated_by": item.adjudicated_by,
        "adjudicated_at_utc": (
            _timestamp(item.adjudicated_at_utc) if item.adjudicated_at_utc else None
        ),
    }


def _canonical_payload(records: Iterable[ResultAvailabilityEvidence]) -> bytes:
    items = list(records)
    if any(not isinstance(item, ResultAvailabilityEvidence) for item in items):
        raise ValueError("all ledger records must be ResultAvailabilityEvidence")
    ids = [item.evidence_id for item in items]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate evidence_id in ledger")
    rows = [_record_dict(item) for item in sorted(items, key=lambda row: row.evidence_id)]
    envelope = {"schema_version": LEDGER_SCHEMA_VERSION, "records": rows}
    return json.dumps(
        envelope, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")


def canonical_evidence_ledger_sha256(
    records: Iterable[ResultAvailabilityEvidence],
) -> str:
    """Hash the canonical, stable serialization of all evidence metadata."""
    return hashlib.sha256(_canonical_payload(records)).hexdigest()


def serialize_evidence_ledger(
    records: Iterable[ResultAvailabilityEvidence],
) -> str:
    """Return deterministic, human-readable JSON including every adjudication state."""
    payload = json.loads(_canonical_payload(records))
    return json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False) + chr(10)


def _parse_timestamp(value: str | None, field: str) -> datetime | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def load_evidence_ledger(path: str | Path) -> list[ResultAvailabilityEvidence]:
    """Load and validate a ledger; unsupported schemas and duplicate IDs fail closed."""
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError("could not read valid evidence ledger JSON") from exc
    if not isinstance(payload, dict) or payload.get("schema_version") != LEDGER_SCHEMA_VERSION:
        raise ValueError("unsupported evidence ledger schema_version")
    if set(payload) != {"schema_version", "records"}:
        raise ValueError("evidence ledger envelope contains missing or unknown fields")
    rows = payload.get("records")
    if not isinstance(rows, list):
        raise ValueError("evidence ledger records must be a list")
    records = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            raise ValueError(f"records[{index}] must be an object")
        required_fields = {
            "evidence_id", "match_id", "source_name", "canonical_url",
            "observed_at_utc", "timestamp_kind", "retrieved_at_utc",
            "raw_evidence_ref", "raw_sha256", "parser_version", "licence_basis",
            "licence_status",
        }
        optional_fields = {"licence_reference", "licence_reviewed_by", "licence_reviewed_at_utc",
                           "adjudication_status", "adjudicated_by", "adjudicated_at_utc"}
        if not required_fields.issubset(row) or not set(row).issubset(required_fields | optional_fields):
            raise ValueError(
                f"records[{index}] contains missing required or unknown fields"
            )
        try:
            record = ResultAvailabilityEvidence(
                evidence_id=row["evidence_id"],
                match_id=row["match_id"],
                source_name=row["source_name"],
                canonical_url=row["canonical_url"],
                observed_at_utc=_parse_timestamp(row["observed_at_utc"], "observed_at_utc"),
                timestamp_kind=row["timestamp_kind"],
                retrieved_at_utc=_parse_timestamp(row["retrieved_at_utc"], "retrieved_at_utc"),
                raw_evidence_ref=row["raw_evidence_ref"],
                raw_sha256=row["raw_sha256"],
                parser_version=row["parser_version"],
                licence_basis=row["licence_basis"],
                licence_status=row["licence_status"],
                licence_reference=row.get("licence_reference"),
                licence_reviewed_by=row.get("licence_reviewed_by"),
                licence_reviewed_at_utc=_parse_timestamp(
                    row.get("licence_reviewed_at_utc"), "licence_reviewed_at_utc"
                ),
                adjudication_status=row.get("adjudication_status", "pending"),
                adjudicated_by=row.get("adjudicated_by"),
                adjudicated_at_utc=_parse_timestamp(
                    row.get("adjudicated_at_utc"), "adjudicated_at_utc"
                ),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"invalid evidence ledger record at index {index}: {exc}") from exc
        records.append(record)
    _canonical_payload(records)  # validates uniqueness and canonicalizability
    return records


def write_evidence_ledger(
    records: Iterable[ResultAvailabilityEvidence], path: str | Path
) -> Path:
    """Write a deterministic ledger file and return its destination."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(serialize_evidence_ledger(records), encoding="utf-8")
    return destination

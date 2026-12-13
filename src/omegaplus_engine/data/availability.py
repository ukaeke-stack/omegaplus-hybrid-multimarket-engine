"""Auditable, version-aware result availability records for strict historical evaluation.

This ledger is deliberately separate from ingestion timestamps. A bulk-import
timestamp is never promoted to public result availability by this module.
"""
from __future__ import annotations

import csv
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Literal

AvailabilityMethod = Literal[
    "provider_timestamp", "archived_observation", "first_observed"
]
ALLOWED_METHODS = {"provider_timestamp", "archived_observation", "first_observed"}
LEDGER_COLUMNS = (
    "match_id", "version_id", "result_available_at_utc",
    "retrieved_at_utc", "result_finalized_at_utc", "availability_method",
    "evidence_ref", "provider",
)


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class ResultAvailability:
    """One immutable observed version of a settled result and its evidence."""

    match_id: str
    version_id: str
    result_available_at_utc: datetime
    retrieved_at_utc: datetime
    availability_method: AvailabilityMethod
    evidence_ref: str
    provider: str
    result_finalized_at_utc: datetime | None = None

    def __post_init__(self) -> None:
        for name in ("match_id", "version_id", "evidence_ref", "provider"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if self.availability_method not in ALLOWED_METHODS:
            raise ValueError(f"availability_method must be one of {sorted(ALLOWED_METHODS)}")
        available = _utc(self.result_available_at_utc, "result_available_at_utc")
        retrieved = _utc(self.retrieved_at_utc, "retrieved_at_utc")
        if available > retrieved:
            raise ValueError("result_available_at_utc cannot be later than retrieved_at_utc")
        if self.result_finalized_at_utc is not None:
            _utc(self.result_finalized_at_utc, "result_finalized_at_utc")


@dataclass(frozen=True, slots=True)
class AvailabilityCoverage:
    fixture_count: int
    covered_fixture_count: int
    missing_fixture_count: int
    orphan_fixture_count: int
    method_counts: dict[str, int]

    @property
    def coverage_rate(self) -> float:
        return self.covered_fixture_count / self.fixture_count if self.fixture_count else 0.0


def validate_availability_ledger(
    records: Iterable[ResultAvailability],
) -> tuple[ResultAvailability, ...]:
    """Validate unique version keys and stable version ordering."""
    rows = tuple(records)
    keys = [(row.match_id, row.version_id) for row in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate (match_id, version_id) availability entries")
    return tuple(sorted(
        rows,
        key=lambda row: (
            row.match_id,
            _utc(row.result_available_at_utc, "result_available_at_utc"),
            row.version_id,
        ),
    ))


def version_visible_at(
    records: Iterable[ResultAvailability],
    *,
    match_id: str,
    cutoff_utc: datetime,
) -> ResultAvailability | None:
    """Return the latest evidenced result version available by cutoff.

    A later correction cannot travel backwards in time. If two versions for a
    fixture claim the same publication instant, fail closed rather than invent
    an ordering.
    """
    cutoff = _utc(cutoff_utc, "cutoff_utc")
    rows = validate_availability_ledger(records)
    eligible = [
        row for row in rows
        if row.match_id == match_id
        and _utc(row.result_available_at_utc, "result_available_at_utc") <= cutoff
    ]
    if not eligible:
        return None
    latest_time = max(_utc(row.result_available_at_utc, "result_available_at_utc") for row in eligible)
    latest = [
        row for row in eligible
        if _utc(row.result_available_at_utc, "result_available_at_utc") == latest_time
    ]
    if len(latest) != 1:
        raise ValueError(
            f"ambiguous result versions for match_id {match_id!r} at {latest_time.isoformat()}"
        )
    return latest[0]


def audit_availability_coverage(
    fixture_ids: Iterable[str],
    records: Iterable[ResultAvailability],
) -> AvailabilityCoverage:
    """Report known availability coverage without inferring missing timestamps."""
    ids = tuple(fixture_ids)
    if len(ids) != len(set(ids)):
        raise ValueError("fixture_ids must be unique")
    rows = validate_availability_ledger(records)
    fixture_set = set(ids)
    covered = {row.match_id for row in rows if row.match_id in fixture_set}
    orphan_ids = {row.match_id for row in rows if row.match_id not in fixture_set}
    methods: dict[str, int] = defaultdict(int)
    for row in rows:
        if row.match_id in fixture_set:
            methods[row.availability_method] += 1
    count = len(covered)
    return AvailabilityCoverage(
        fixture_count=len(ids),
        covered_fixture_count=count,
        missing_fixture_count=len(ids) - count,
        orphan_fixture_count=len(orphan_ids),
        method_counts=dict(sorted(methods.items())),
    )


def write_availability_ledger(
    records: Iterable[ResultAvailability], path: str | Path
) -> Path:
    """Write a deterministic UTF-8 CSV ledger; never overwrite evidence silently."""
    rows = validate_availability_ledger(records)
    if not rows:
        raise ValueError("cannot write an empty availability ledger")
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=LEDGER_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({
                "match_id": row.match_id,
                "version_id": row.version_id,
                "result_available_at_utc": _utc(row.result_available_at_utc, "result_available_at_utc").isoformat().replace("+00:00", "Z"),
                "retrieved_at_utc": _utc(row.retrieved_at_utc, "retrieved_at_utc").isoformat().replace("+00:00", "Z"),
                "result_finalized_at_utc": _utc(row.result_finalized_at_utc, "result_finalized_at_utc").isoformat().replace("+00:00", "Z") if row.result_finalized_at_utc else "",
                "availability_method": row.availability_method,
                "evidence_ref": row.evidence_ref,
                "provider": row.provider,
            })
    return destination


def read_availability_ledger(path: str | Path) -> tuple[ResultAvailability, ...]:
    """Read and fully validate a ledger with the exact declared CSV schema."""
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != LEDGER_COLUMNS:
            raise ValueError("CSV header does not match result availability ledger schema")
        rows = []
        for line, row in enumerate(reader, start=2):
            try:
                available = datetime.fromisoformat(row["result_available_at_utc"].replace("Z", "+00:00"))
                retrieved = datetime.fromisoformat(row["retrieved_at_utc"].replace("Z", "+00:00"))
                finalized = datetime.fromisoformat(row["result_finalized_at_utc"].replace("Z", "+00:00")) if row["result_finalized_at_utc"] else None
                rows.append(ResultAvailability(
                    match_id=row["match_id"], version_id=row["version_id"],
                    result_available_at_utc=available, retrieved_at_utc=retrieved,
                    result_finalized_at_utc=finalized,
                    availability_method=row["availability_method"],
                    evidence_ref=row["evidence_ref"], provider=row["provider"],
                ))
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError(f"line {line}: invalid availability record: {exc}") from exc
    return validate_availability_ledger(rows)

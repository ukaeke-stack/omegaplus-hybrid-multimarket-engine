"""Durable, deterministic storage and validation for immutable result score versions.

Availability evidence and score payloads are stored separately, then joined only
by the exact (match_id, version_id) key. This module never manufactures
publication timestamps or version identifiers.
"""
from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from omegaplus_engine.data.availability import (
    ResultAvailability,
    validate_availability_ledger,
)
from omegaplus_engine.data.schema_v2 import (
    CanonicalMatchV2,
    CanonicalResultVersion,
    validate_result_versions,
)

RESULT_VERSION_COLUMNS = (
    "match_id", "version_id", "home_goals", "away_goals",
)


@dataclass(frozen=True, slots=True)
class ResultVersionBundleAudit:
    canonical_fixture_count: int
    availability_version_count: int
    score_snapshot_count: int
    missing_score_snapshot_count: int
    orphan_score_snapshot_count: int
    unknown_fixture_count: int
    score_snapshot_sha256: str

    @property
    def complete(self) -> bool:
        return (
            self.canonical_fixture_count > 0
            and self.availability_version_count > 0
            and self.missing_score_snapshot_count == 0
            and self.orphan_score_snapshot_count == 0
            and self.unknown_fixture_count == 0
            and self.availability_version_count == self.score_snapshot_count
        )


def _validated_versions(
    records: Iterable[CanonicalResultVersion],
) -> tuple[CanonicalResultVersion, ...]:
    rows = tuple(records)
    validate_result_versions(rows)
    return tuple(sorted(rows, key=lambda row: (row.match_id, row.version_id)))


def result_versions_sha256(
    records: Iterable[CanonicalResultVersion],
) -> str:
    """Hash normalized score-version rows in deterministic key order."""
    rows = _validated_versions(records)
    payload = json.dumps(
        [
            {
                "match_id": row.match_id,
                "version_id": row.version_id,
                "home_goals": row.home_goals,
                "away_goals": row.away_goals,
            }
            for row in rows
        ],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def write_result_versions(
    records: Iterable[CanonicalResultVersion],
    path: str | Path,
) -> Path:
    """Write a deterministic score snapshot CSV; reject empty or duplicate data."""
    rows = _validated_versions(records)
    if not rows:
        raise ValueError("cannot write an empty result-version snapshot")
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(
            handle, fieldnames=RESULT_VERSION_COLUMNS, lineterminator="\n"
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({
                "match_id": row.match_id,
                "version_id": row.version_id,
                "home_goals": row.home_goals,
                "away_goals": row.away_goals,
            })
    return destination


def read_result_versions(path: str | Path) -> tuple[CanonicalResultVersion, ...]:
    """Read and validate a score-version snapshot with an exact CSV header."""
    rows: list[CanonicalResultVersion] = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != RESULT_VERSION_COLUMNS:
            raise ValueError("CSV header does not match result-version snapshot schema")
        for line, row in enumerate(reader, start=2):
            try:
                rows.append(CanonicalResultVersion(
                    match_id=row["match_id"],
                    version_id=row["version_id"],
                    home_goals=int(row["home_goals"]),
                    away_goals=int(row["away_goals"]),
                ))
            except (KeyError, ValueError, TypeError) as exc:
                raise ValueError(
                    f"line {line}: invalid result-version snapshot: {exc}"
                ) from exc
    if not rows:
        raise ValueError("result-version snapshot contains no records")
    return _validated_versions(rows)


def audit_result_version_bundle(
    canonical_matches: Sequence[CanonicalMatchV2],
    availability_ledger: Sequence[ResultAvailability],
    result_versions: Sequence[CanonicalResultVersion],
    *,
    require_complete: bool = True,
) -> ResultVersionBundleAudit:
    """Audit exact joins between canonical fixtures, availability and score versions.

    The strict default requires every availability version to have one immutable
    score snapshot, every snapshot to have availability evidence, and every
    referenced match to exist in the canonical fixture snapshot.
    """
    fixture_ids = [row.match_id for row in canonical_matches]
    if len(fixture_ids) != len(set(fixture_ids)):
        raise ValueError("canonical fixture snapshot contains duplicate match IDs")

    ledger = validate_availability_ledger(availability_ledger)
    versions = _validated_versions(result_versions)
    ledger_keys = {(row.match_id, row.version_id) for row in ledger}
    version_keys = {(row.match_id, row.version_id) for row in versions}
    fixture_set = set(fixture_ids)

    audit = ResultVersionBundleAudit(
        canonical_fixture_count=len(fixture_ids),
        availability_version_count=len(ledger_keys),
        score_snapshot_count=len(version_keys),
        missing_score_snapshot_count=len(ledger_keys - version_keys),
        orphan_score_snapshot_count=len(version_keys - ledger_keys),
        unknown_fixture_count=len({
            match_id for match_id, _ in ledger_keys | version_keys
            if match_id not in fixture_set
        }),
        score_snapshot_sha256=result_versions_sha256(versions),
    )
    if require_complete and not audit.complete:
        raise ValueError(
            "incomplete result-version bundle: "
            f"missing_score_snapshots={audit.missing_score_snapshot_count}, "
            f"orphan_score_snapshots={audit.orphan_score_snapshot_count}, "
            f"unknown_fixtures={audit.unknown_fixture_count}, "
            f"availability_versions={audit.availability_version_count}"
        )
    return audit

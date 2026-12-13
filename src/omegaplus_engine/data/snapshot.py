"""Stable canonical CSV snapshots for imported historical match records."""
from __future__ import annotations

import csv
from pathlib import Path

from omegaplus_engine.data.ingest import MatchRecord, REQUIRED_COLUMNS, load_matches_csv


def write_canonical_snapshot(records: list[MatchRecord], path: str | Path) -> Path:
    """Write records in deterministic match-ID order using the canonical schema."""
    if not records:
        raise ValueError("cannot write an empty canonical snapshot")
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REQUIRED_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for record in sorted(records, key=lambda item: item.match_id):
            writer.writerow({
                "match_id": record.match_id,
                "kickoff_utc": record.kickoff_utc.isoformat().replace("+00:00", "Z"),
                "competition": record.competition,
                "home_team": record.home_team,
                "away_team": record.away_team,
                "home_goals": record.home_goals,
                "away_goals": record.away_goals,
                "source": record.source,
                "retrieved_at_utc": record.retrieved_at_utc.isoformat().replace("+00:00", "Z"),
            })
    return destination


def verify_canonical_snapshot(path: str | Path, expected: list[MatchRecord]) -> None:
    """Reload a written snapshot and compare normalized record fingerprints."""
    from omegaplus_engine.data.manifest import canonical_records_sha256

    actual = load_matches_csv(path)
    if canonical_records_sha256(actual) != canonical_records_sha256(expected):
        raise ValueError("canonical snapshot verification failed")

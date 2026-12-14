"""Strict CSV ingestion for canonical historical match records."""

from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

REQUIRED_COLUMNS = (
    "match_id",
    "kickoff_utc",
    "competition",
    "home_team",
    "away_team",
    "home_goals",
    "away_goals",
    "source",
    "retrieved_at_utc",
)


@dataclass(frozen=True, slots=True)
class MatchRecord:
    match_id: str
    kickoff_utc: datetime
    competition: str
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int
    source: str
    retrieved_at_utc: datetime

    @property
    def over_2_5(self) -> bool:
        """Return the settled Over 2.5 target (three or more total goals)."""
        return self.home_goals + self.away_goals >= 3


def _parse_timestamp(value: str, field: str, line_number: int) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(
            f"line {line_number}: {field} must be a valid ISO-8601 timestamp"
        ) from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"line {line_number}: {field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _parse_score(value: str, field: str, line_number: int) -> int:
    try:
        score = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"line {line_number}: {field} must be an integer") from exc
    if score < 0:
        raise ValueError(f"line {line_number}: {field} cannot be negative")
    return score


def parse_match_rows(rows: Iterable[dict[str, str]]) -> list[MatchRecord]:
    """Validate rows and return canonical records; fail rather than silently repair."""
    records: list[MatchRecord] = []
    seen_ids: set[str] = set()

    for line_number, row in enumerate(rows, start=2):
        values = {key: (row.get(key) or "").strip() for key in REQUIRED_COLUMNS}
        missing = [key for key, value in values.items() if not value]
        if missing:
            raise ValueError(
                f"line {line_number}: missing required value(s): {', '.join(missing)}"
            )

        match_id = values["match_id"]
        if match_id in seen_ids:
            raise ValueError(f"line {line_number}: duplicate match_id {match_id!r}")
        seen_ids.add(match_id)

        kickoff = _parse_timestamp(values["kickoff_utc"], "kickoff_utc", line_number)
        retrieved = _parse_timestamp(
            values["retrieved_at_utc"], "retrieved_at_utc", line_number
        )
        if retrieved < kickoff:
            raise ValueError(
                f"line {line_number}: retrieved_at_utc precedes kickoff_utc; "
                "check source semantics or timestamp data"
            )

        records.append(
            MatchRecord(
                match_id=match_id,
                kickoff_utc=kickoff,
                competition=values["competition"],
                home_team=values["home_team"],
                away_team=values["away_team"],
                home_goals=_parse_score(values["home_goals"], "home_goals", line_number),
                away_goals=_parse_score(values["away_goals"], "away_goals", line_number),
                source=values["source"],
                retrieved_at_utc=retrieved,
            )
        )
    return records


def load_matches_csv(path: str | Path) -> list[MatchRecord]:
    """Load a UTF-8 CSV using the canonical v1 column contract."""
    source_path = Path(path)
    with source_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("CSV is empty or has no header")
        missing_columns = sorted(set(REQUIRED_COLUMNS) - set(reader.fieldnames))
        if missing_columns:
            raise ValueError(
                f"CSV is missing required column(s): {', '.join(missing_columns)}"
            )
        records = parse_match_rows(reader)
    if not records:
        raise ValueError("CSV contains no match records")
    return records


def fingerprint_match_records(records: Iterable[MatchRecord]) -> str:
    """Return a deterministic SHA-256 fingerprint for validated settled records.

    Records are sorted by match_id so input ordering does not affect identity.
    Every field that can change the evaluated sample or its provenance is bound
    into the digest. Duplicate IDs and malformed records are rejected.
    """
    canonical = []
    seen: set[str] = set()
    for record in records:
        if not isinstance(record, MatchRecord):
            raise ValueError("dataset fingerprint requires MatchRecord values")
        if not isinstance(record.match_id, str) or not record.match_id.strip():
            raise ValueError("match_id must be non-empty")
        if record.match_id in seen:
            raise ValueError(f"duplicate match_id {record.match_id!r}")
        seen.add(record.match_id)
        for name, value in (("kickoff_utc", record.kickoff_utc),
                            ("retrieved_at_utc", record.retrieved_at_utc)):
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
        kickoff = record.kickoff_utc.astimezone(timezone.utc)
        retrieved = record.retrieved_at_utc.astimezone(timezone.utc)
        if retrieved < kickoff:
            raise ValueError("retrieved_at_utc precedes kickoff_utc")
        for name in ("competition", "home_team", "away_team", "source"):
            value = getattr(record, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        for name in ("home_goals", "away_goals"):
            value = getattr(record, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        canonical.append({
            "match_id": record.match_id,
            "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "competition": record.competition,
            "home_team": record.home_team,
            "away_team": record.away_team,
            "home_goals": record.home_goals,
            "away_goals": record.away_goals,
            "source": record.source,
            "retrieved_at_utc": retrieved.isoformat().replace("+00:00", "Z"),
        })
    if not canonical:
        raise ValueError("dataset fingerprint requires at least one match record")
    canonical.sort(key=lambda item: item["match_id"])
    payload = json.dumps(
        {"schema": "omegaplus.match-record-dataset.v1", "records": canonical},
        sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False,
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()

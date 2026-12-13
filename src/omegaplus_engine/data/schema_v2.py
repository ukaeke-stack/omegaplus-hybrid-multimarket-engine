"""Canonical match schema v2 with explicit date precision and row provenance.

The v1 MatchRecord contract remains unchanged for backward compatibility.
"""
from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable

SCHEMA_VERSION = "canonical-match-v2"
V2_COLUMNS = (
    "match_id", "competition_id", "competition_name", "country", "season", "round",
    "match_date", "kickoff_utc", "date_precision", "home_team", "away_team",
    "home_goals", "away_goals", "source", "retrieved_at_utc",
    "upstream_source", "upstream_source_url", "upstream_licence",
    "source_row_number",
)
V2_LEGACY_COLUMNS = V2_COLUMNS[:-1]


@dataclass(frozen=True, slots=True)
class CanonicalMatchV2:
    match_id: str
    competition_id: str
    competition_name: str
    country: str
    season: str
    round: str | None
    match_date: date
    kickoff_utc: datetime | None
    date_precision: str
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int
    source: str
    retrieved_at_utc: datetime
    upstream_source: str
    upstream_source_url: str
    upstream_licence: str
    source_row_number: int | None = None

    def __post_init__(self) -> None:
        if not self.match_id.strip() or not self.competition_id.strip():
            raise ValueError("match_id and competition_id must be non-empty")
        if self.date_precision not in {"date", "timestamp"}:
            raise ValueError("date_precision must be 'date' or 'timestamp'")
        if self.date_precision == "date" and self.kickoff_utc is not None:
            raise ValueError("date-precision records cannot claim a kickoff timestamp")
        if self.date_precision == "timestamp" and self.kickoff_utc is None:
            raise ValueError("timestamp-precision records require kickoff_utc")
        if self.kickoff_utc is not None:
            if self.kickoff_utc.tzinfo is None or self.kickoff_utc.utcoffset() is None:
                raise ValueError("kickoff_utc must be timezone-aware")
            if self.kickoff_utc.astimezone(timezone.utc).date() != self.match_date:
                raise ValueError("match_date must equal kickoff_utc's UTC calendar date")
        if self.retrieved_at_utc.tzinfo is None or self.retrieved_at_utc.utcoffset() is None:
            raise ValueError("retrieved_at_utc must be timezone-aware")
        if self.home_goals < 0 or self.away_goals < 0:
            raise ValueError("scores cannot be negative")
        if self.source_row_number is not None and (
            isinstance(self.source_row_number, bool)
            or not isinstance(self.source_row_number, int)
            or self.source_row_number < 2
        ):
            raise ValueError("source_row_number must be a CSV data row number >= 2")
        if self.home_team.casefold() == self.away_team.casefold():
            raise ValueError("home_team and away_team cannot be identical")
        for name, value in (("source", self.source), ("upstream_source", self.upstream_source),
                            ("upstream_source_url", self.upstream_source_url),
                            ("upstream_licence", self.upstream_licence)):
            if not value.strip():
                raise ValueError(f"{name} must be non-empty")

    @property
    def over_2_5(self) -> bool:
        return self.home_goals + self.away_goals >= 3



@dataclass(frozen=True, slots=True)
class CanonicalResultVersion:
    """Immutable score snapshot bound to one evidenced result version."""

    match_id: str
    version_id: str
    home_goals: int
    away_goals: int

    def __post_init__(self) -> None:
        if not isinstance(self.match_id, str) or not self.match_id.strip():
            raise ValueError("match_id must be a non-empty string")
        if not isinstance(self.version_id, str) or not self.version_id.strip():
            raise ValueError("version_id must be a non-empty string")
        if isinstance(self.home_goals, bool) or not isinstance(self.home_goals, int) or self.home_goals < 0:
            raise ValueError("home_goals must be a non-negative integer")
        if isinstance(self.away_goals, bool) or not isinstance(self.away_goals, int) or self.away_goals < 0:
            raise ValueError("away_goals must be a non-negative integer")


def validate_result_versions(records: Iterable[CanonicalResultVersion]) -> dict[tuple[str, str], CanonicalResultVersion]:
    """Index unique score snapshots by their immutable match/version key."""
    rows = tuple(records)
    keys = [(row.match_id, row.version_id) for row in rows]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate (match_id, version_id) result score snapshots")
    return {(row.match_id, row.version_id): row for row in rows}


def to_feature_match_record(record: CanonicalMatchV2):
    """Bridge timestamp-verified v2 rows to the legacy rolling-feature contract.

    Date-only historical rows are intentionally rejected: inventing a kickoff
    time would create false temporal ordering and potential feature leakage.
    """
    if record.date_precision != "timestamp" or record.kickoff_utc is None:
        raise ValueError(
            "date-only canonical v2 records cannot enter kickoff-ordered features"
        )
    from omegaplus_engine.data.ingest import MatchRecord

    return MatchRecord(
        match_id=record.match_id,
        kickoff_utc=record.kickoff_utc.astimezone(timezone.utc),
        competition=record.competition_name,
        home_team=record.home_team,
        away_team=record.away_team,
        home_goals=record.home_goals,
        away_goals=record.away_goals,
        source=record.source,
        retrieved_at_utc=record.retrieved_at_utc.astimezone(timezone.utc),
    )


def from_wfd_record(record, *, retrieved_at_utc: datetime) -> CanonicalMatchV2:
    """Convert the source-native WFD adapter record without losing date or licence data."""
    if retrieved_at_utc.tzinfo is None or retrieved_at_utc.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    return CanonicalMatchV2(
        match_id=record.match_id,
        competition_id=record.competition_id,
        competition_name=record.competition_name,
        country=record.country,
        season=record.season,
        round=record.round,
        match_date=record.match_date,
        kickoff_utc=record.kickoff_utc,
        date_precision=record.date_precision,
        home_team=record.home_team,
        away_team=record.away_team,
        home_goals=record.home_goals,
        away_goals=record.away_goals,
        source="world_football_database_v1",
        retrieved_at_utc=retrieved_at_utc.astimezone(timezone.utc),
        upstream_source=record.upstream_source,
        upstream_source_url=record.upstream_source_url,
        upstream_licence=record.upstream_licence,
        source_row_number=record.source_row_number,
    )


def _row(record: CanonicalMatchV2) -> dict[str, str | int]:
    return {
        "match_id": record.match_id,
        "competition_id": record.competition_id,
        "competition_name": record.competition_name,
        "country": record.country,
        "season": record.season,
        "round": record.round or "",
        "match_date": record.match_date.isoformat(),
        "kickoff_utc": record.kickoff_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if record.kickoff_utc else "",
        "date_precision": record.date_precision,
        "home_team": record.home_team,
        "away_team": record.away_team,
        "home_goals": record.home_goals,
        "away_goals": record.away_goals,
        "source": record.source,
        "retrieved_at_utc": record.retrieved_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "upstream_source": record.upstream_source,
        "upstream_source_url": record.upstream_source_url,
        "upstream_licence": record.upstream_licence,
        "source_row_number": (
            record.source_row_number if record.source_row_number is not None else ""
        ),
    }


def write_v2_snapshot(records: list[CanonicalMatchV2], path: str | Path) -> Path:
    if not records:
        raise ValueError("cannot write an empty canonical v2 snapshot")
    ids = [record.match_id for record in records]
    if len(ids) != len(set(ids)):
        raise ValueError("canonical v2 snapshot contains duplicate match_id values")
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=V2_COLUMNS, lineterminator="\n")
        writer.writeheader()
        for record in sorted(records, key=lambda item: item.match_id):
            writer.writerow(_row(record))
    return destination


def read_v2_snapshot(
    path: str | Path, *, allow_duplicate_match_ids: bool = False
) -> list[CanonicalMatchV2]:
    records = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or tuple(reader.fieldnames) not in (
            V2_COLUMNS, V2_LEGACY_COLUMNS
        ):
            raise ValueError("CSV header does not match canonical-match-v2")
        for line, row in enumerate(reader, start=2):
            try:
                match_date = date.fromisoformat(row["match_date"])
                kickoff = datetime.fromisoformat(row["kickoff_utc"].replace("Z", "+00:00")) if row["kickoff_utc"] else None
                retrieved = datetime.fromisoformat(row["retrieved_at_utc"].replace("Z", "+00:00"))
                record = CanonicalMatchV2(
                    match_id=row["match_id"], competition_id=row["competition_id"],
                    competition_name=row["competition_name"], country=row["country"],
                    season=row["season"], round=row["round"] or None,
                    match_date=match_date, kickoff_utc=kickoff,
                    date_precision=row["date_precision"], home_team=row["home_team"],
                    away_team=row["away_team"], home_goals=int(row["home_goals"]),
                    away_goals=int(row["away_goals"]), source=row["source"],
                    retrieved_at_utc=retrieved, upstream_source=row["upstream_source"],
                    upstream_source_url=row["upstream_source_url"],
                    upstream_licence=row["upstream_licence"],
                    source_row_number=(
                        int(row["source_row_number"])
                        if row.get("source_row_number") else None
                    ),
                )
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError(f"line {line}: invalid canonical v2 record: {exc}") from exc
            records.append(record)
    if not records:
        raise ValueError("canonical v2 snapshot contains no records")
    if len({record.match_id for record in records}) != len(records):
        raise ValueError("canonical v2 snapshot contains duplicate match_id values")
    return records


def canonical_v2_sha256(records: Iterable[CanonicalMatchV2]) -> str:
    payload = json.dumps(
        [_row(record) for record in sorted(records, key=lambda item: item.match_id)],
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

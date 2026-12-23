"""Canonical match schema v3 with explicit sport identity.

Canonical-match-v2 remains readable and unchanged. V3 requires a registered
sport_id and uses (sport_id, match_id) as its fixture identity. Legacy v2 rows
must not be upgraded by guessing a sport; callers need source-backed scope.
"""
from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Iterable

from omegaplus_engine.sports.catalog import SPORTS

SCHEMA_VERSION = "canonical-match-v3"
V3_COLUMNS = (
    "sport_id", "match_id", "competition_id", "competition_name", "country",
    "season", "round", "match_date", "kickoff_utc", "date_precision",
    "home_team", "away_team", "home_goals", "away_goals", "source",
    "retrieved_at_utc", "upstream_source", "upstream_source_url",
    "upstream_licence",
)


@dataclass(frozen=True, slots=True)
class CanonicalMatchV3:
    sport_id: str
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

    def __post_init__(self) -> None:
        if not isinstance(self.sport_id, str) or not self.sport_id.strip():
            raise ValueError("sport_id must be a non-empty registered identifier")
        try:
            SPORTS.get(self.sport_id)
        except KeyError as exc:
            raise ValueError(f"unknown sport_id {self.sport_id!r}") from exc
        for name, value in (("match_id", self.match_id), ("competition_id", self.competition_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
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
        if not isinstance(self.retrieved_at_utc, datetime) or self.retrieved_at_utc.tzinfo is None or self.retrieved_at_utc.utcoffset() is None:
            raise ValueError("retrieved_at_utc must be timezone-aware")
        if isinstance(self.home_goals, bool) or not isinstance(self.home_goals, int) or self.home_goals < 0:
            raise ValueError("home_goals must be a non-negative integer")
        if isinstance(self.away_goals, bool) or not isinstance(self.away_goals, int) or self.away_goals < 0:
            raise ValueError("away_goals must be a non-negative integer")
        if not self.home_team.strip() or not self.away_team.strip() or self.home_team.casefold() == self.away_team.casefold():
            raise ValueError("home_team and away_team must be non-empty and distinct")
        for name, value in (("source", self.source), ("upstream_source", self.upstream_source),
                            ("upstream_source_url", self.upstream_source_url),
                            ("upstream_licence", self.upstream_licence)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")

    @property
    def identity(self) -> tuple[str, str]:
        return self.sport_id, self.match_id

    @property
    def over_2_5(self) -> bool:
        if self.sport_id != "football":
            raise ValueError("Over 2.5 goals is a football-specific target")
        return self.home_goals + self.away_goals >= 3


def to_feature_match_record(record: CanonicalMatchV3):
    """Bridge a timestamped v3 record while retaining its explicit sport scope."""
    if record.date_precision != "timestamp" or record.kickoff_utc is None:
        raise ValueError("date-only canonical v3 records cannot enter kickoff-ordered features")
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
        sport_id=record.sport_id,
    )


def from_wfd_record(record, *, retrieved_at_utc: datetime) -> CanonicalMatchV3:
    """Convert the football-only WFD adapter at its explicit source boundary."""
    if retrieved_at_utc.tzinfo is None or retrieved_at_utc.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    return CanonicalMatchV3(
        sport_id="football",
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
    )


def _row(record: CanonicalMatchV3) -> dict[str, str | int]:
    return {
        "sport_id": record.sport_id,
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
    }


def write_v3_snapshot(records: list[CanonicalMatchV3], path: str | Path) -> Path:
    if not records:
        raise ValueError("cannot write an empty canonical v3 snapshot")
    identities = [record.identity for record in records]
    if len(identities) != len(set(identities)):
        raise ValueError("canonical v3 snapshot contains duplicate (sport_id, match_id) identities")
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=V3_COLUMNS, lineterminator="\\n")
        writer.writeheader()
        for record in sorted(records, key=lambda item: item.identity):
            writer.writerow(_row(record))
    return destination


def read_v3_snapshot(path: str | Path) -> list[CanonicalMatchV3]:
    records = []
    with Path(path).open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None or tuple(reader.fieldnames) != V3_COLUMNS:
            raise ValueError("CSV header does not match canonical-match-v3")
        for line, row in enumerate(reader, start=2):
            try:
                match_date = date.fromisoformat(row["match_date"])
                kickoff = datetime.fromisoformat(row["kickoff_utc"].replace("Z", "+00:00")) if row["kickoff_utc"] else None
                retrieved = datetime.fromisoformat(row["retrieved_at_utc"].replace("Z", "+00:00"))
                records.append(CanonicalMatchV3(
                    sport_id=row["sport_id"], match_id=row["match_id"],
                    competition_id=row["competition_id"], competition_name=row["competition_name"],
                    country=row["country"], season=row["season"], round=row["round"] or None,
                    match_date=match_date, kickoff_utc=kickoff, date_precision=row["date_precision"],
                    home_team=row["home_team"], away_team=row["away_team"],
                    home_goals=int(row["home_goals"]), away_goals=int(row["away_goals"]),
                    source=row["source"], retrieved_at_utc=retrieved,
                    upstream_source=row["upstream_source"], upstream_source_url=row["upstream_source_url"],
                    upstream_licence=row["upstream_licence"],
                ))
            except (ValueError, TypeError, KeyError) as exc:
                raise ValueError(f"line {line}: invalid canonical v3 record: {exc}") from exc
    if not records:
        raise ValueError("canonical v3 snapshot contains no records")
    identities = [record.identity for record in records]
    if len(identities) != len(set(identities)):
        raise ValueError("canonical v3 snapshot contains duplicate (sport_id, match_id) identities")
    return records


def canonical_v3_sha256(records: Iterable[CanonicalMatchV3]) -> str:
    payload = json.dumps(
        [_row(record) for record in sorted(records, key=lambda item: item.identity)],
        sort_keys=True, separators=(",", ":"), ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

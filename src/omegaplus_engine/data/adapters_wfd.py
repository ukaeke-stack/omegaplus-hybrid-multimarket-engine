"""Strict, provenance-preserving reader for World Football Database CSV releases.

This adapter returns source-native records rather than MatchRecord: WFD date-only
values are not kickoff timestamps, and row-level upstream licensing metadata must
survive until the canonical schema supports both.
"""
from __future__ import annotations

import csv
import hashlib
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from omegaplus_engine.data.manifest import sha256_file

WFD_DATASET_VERSION = "1.0.0"
WFD_DOI = "10.5281/zenodo.24420784"
WFD_DATASET_URL = "https://huggingface.co/datasets/mattcrawford/world-football-match-results"
WFD_LICENSE = "CC BY 4.0"

REQUIRED_COLUMNS = (
    "competition_id", "competition_name", "country", "season", "date",
    "home_team", "away_team", "home_goals", "away_goals",
    "upstream_source", "upstream_source_url", "upstream_licence",
)


@dataclass(frozen=True, slots=True)
class WorldFootballDatabaseRecord:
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
    upstream_source: str
    upstream_source_url: str
    upstream_licence: str
    source_row_number: int


@dataclass(frozen=True, slots=True)
class WFDDateQuarantine:
    source_row_number: int
    reason: str
    raw_row: dict[str, str]


def _required(row: dict[str, str], key: str, line: int) -> str:
    value = (row.get(key) or "").strip()
    if not value:
        raise ValueError(f"line {line}: missing required value {key!r}")
    return value


def _score(row: dict[str, str], key: str, line: int) -> int:
    value = _required(row, key, line)
    try:
        parsed = int(value)
    except ValueError as exc:
        raise ValueError(f"line {line}: {key} must be an integer") from exc
    if parsed < 0:
        raise ValueError(f"line {line}: {key} cannot be negative")
    return parsed


def _date_fields(value: str, line: int) -> tuple[date, datetime | None, str]:
    raw = value.strip()
    try:
        if len(raw) == 10:
            parsed_date = date.fromisoformat(raw)
            return parsed_date, None, "date"
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"line {line}: date must be ISO date or ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"line {line}: timestamp date must include a timezone")
    utc = parsed.astimezone(timezone.utc)
    return utc.date(), utc, "timestamp"


class WorldFootballDatabaseCsvAdapter:
    """Read WFD v1.0.0 only after caller verifies the expected release checksum."""

    def __init__(self, path: str | Path, *, expected_sha256: str) -> None:
        if len(expected_sha256) != 64 or any(c not in "0123456789abcdefABCDEF" for c in expected_sha256):
            raise ValueError("expected_sha256 must be a 64-character hexadecimal digest")
        self.path = Path(path)
        self.expected_sha256 = expected_sha256.lower()

    def fetch_matches(self, *, quarantine_invalid_dates: bool = False) -> list[WorldFootballDatabaseRecord]:
        """Read valid rows; optionally quarantine rows with blank or invalid dates.

        All non-date validation errors remain fatal. Quarantine retains the parsed
        CSV fields and physical source line; it never fabricates a match date.
        """
        self.quarantined_rows: list[WFDDateQuarantine] = []
        actual = sha256_file(self.path)
        if actual != self.expected_sha256:
            raise ValueError("WFD release SHA-256 does not match the independently supplied expected digest")
        records: list[WorldFootballDatabaseRecord] = []
        with self.path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise ValueError("WFD CSV is empty or has no header")
            missing = sorted(set(REQUIRED_COLUMNS) - set(reader.fieldnames))
            if missing:
                raise ValueError(f"WFD CSV missing required columns: {', '.join(missing)}")
            for row in reader:
                # DictReader.line_num counts physical source lines, including
                # embedded newlines inside quoted CSV fields.
                line = reader.line_num
                competition_id = _required(row, "competition_id", line)
                competition_name = _required(row, "competition_name", line)
                country = _required(row, "country", line)
                season = _required(row, "season", line)
                home = _required(row, "home_team", line)
                away = _required(row, "away_team", line)
                if home.casefold() == away.casefold():
                    raise ValueError(f"line {line}: home_team and away_team cannot be identical")
                upstream_source = _required(row, "upstream_source", line)
                upstream_url = _required(row, "upstream_source_url", line)
                parsed_url = urlparse(upstream_url)
                if parsed_url.scheme != "https" or not parsed_url.netloc:
                    raise ValueError(f"line {line}: upstream_source_url must be an HTTPS URL")
                licence = _required(row, "upstream_licence", line)
                optional_round = (row.get("round") or "").strip() or None
                home_goals = _score(row, "home_goals", line)
                away_goals = _score(row, "away_goals", line)
                try:
                    match_date, kickoff, precision = _date_fields(_required(row, "date", line), line)
                except ValueError as exc:
                    if not quarantine_invalid_dates or "date" not in str(exc).casefold():
                        raise
                    self.quarantined_rows.append(WFDDateQuarantine(
                        source_row_number=line, reason=str(exc),
                        raw_row={key: (value or "") for key, value in row.items() if key is not None},
                    ))
                    continue
                identity = {
                    "competition_id": competition_id,
                    "date": _required(row, "date", line),
                    "home_team": home,
                    "away_team": away,
                    "home_goals": home_goals,
                    "away_goals": away_goals,
                    "upstream_source": upstream_source,
                }
                row_hash = hashlib.sha256(
                    repr(sorted(identity.items())).encode("utf-8")
                ).hexdigest()
                match_id = f"wfd-v{WFD_DATASET_VERSION}-r{line}-{row_hash[:16]}"
                records.append(WorldFootballDatabaseRecord(
                    match_id=match_id,
                    competition_id=competition_id,
                    competition_name=competition_name,
                    country=country,
                    season=season,
                    round=optional_round,
                    match_date=match_date,
                    kickoff_utc=kickoff,
                    date_precision=precision,
                    home_team=home,
                    away_team=away,
                    home_goals=home_goals,
                    away_goals=away_goals,
                    upstream_source=upstream_source,
                    upstream_source_url=upstream_url,
                    upstream_licence=licence,
                    source_row_number=line,
                ))
        if not records and not self.quarantined_rows:
            raise ValueError("WFD CSV contains no match records")
        return records

    def release_metadata(self) -> dict[str, str]:
        return {
            "dataset": "World Football Database historical match results",
            "dataset_version": WFD_DATASET_VERSION,
            "doi": WFD_DOI,
            "dataset_url": WFD_DATASET_URL,
            "declared_release_license": WFD_LICENSE,
            "source_file": self.path.name,
            "source_sha256": sha256_file(self.path),
            "match_id_derivation": "SHA-256 of selected source identity fields plus physical CSV row number",
            "date_semantics": "date-only values remain dates; only explicit timezone-aware timestamps populate kickoff_utc",
        }

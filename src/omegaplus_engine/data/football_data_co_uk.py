"""Strict Football-Data.co.uk CSV adapter.

The adapter preserves source-local kickoff text and bookmaker columns in a
separate source-native record. Canonical v2 rows remain date-only because the
CSV's Time field does not identify a verified timezone.
"""
from __future__ import annotations

import csv
import hashlib
import math
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2

SOURCE_ID = "football_data_co_uk"
REQUIRED_COLUMNS = ("Div", "Date", "HomeTeam", "AwayTeam", "FTHG", "FTAG")
ODDS_PREFIXES = (
    "B365", "BW", "BF", "PS", "WH", "1X", "Max", "Avg", "VC",
    "IW", "LB", "GB", "BS", "P",
)


@dataclass(frozen=True, slots=True)
class FootballDataCsvRow:
    canonical: CanonicalMatchV2
    source_file: str
    source_sha256: str
    source_row_number: int
    division_code: str
    kickoff_local: str | None
    result_code: str | None
    half_time_home_goals: int | None
    half_time_away_goals: int | None
    statistics: dict[str, int | None]
    odds: dict[str, str]


def _parse_date(value: str, line: int) -> date:
    raw = value.strip()
    for fmt in ("%d/%m/%y", "%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            pass
    raise ValueError(f"line {line}: Date must be dd/mm/yy, dd/mm/yyyy or yyyy-mm-dd")


def _optional_int(value: str | None, field: str, line: int) -> int | None:
    raw = (value or "").strip()
    if not raw:
        return None
    try:
        result = int(raw)
    except ValueError as exc:
        raise ValueError(f"line {line}: {field} must be an integer when present") from exc
    if result < 0:
        raise ValueError(f"line {line}: {field} cannot be negative")
    return result


def _score(row: dict[str, str], key: str, line: int) -> int:
    value = _optional_int(row.get(key), key, line)
    if value is None:
        raise ValueError(f"line {line}: missing required settled score {key}")
    return value


def _optional_float_text(value: str | None, field: str, line: int) -> str:
    raw = (value or "").strip()
    if not raw:
        return ""
    try:
        number = float(raw)
    except ValueError as exc:
        raise ValueError(f"line {line}: {field} must be a finite decimal odds value") from exc
    if not math.isfinite(number) or number <= 1.0:
        raise ValueError(f"line {line}: {field} must be finite decimal odds greater than 1.0")
    return raw


class FootballDataCoUkCsvAdapter:
    """Read one checksum-pinned Football-Data.co.uk historical CSV."""

    def __init__(
        self,
        path: str | Path,
        *,
        expected_sha256: str,
        competition_metadata: dict[str, dict[str, str]],
        retrieved_at_utc: datetime,
        upstream_source_url: str,
        upstream_licence: str,
    ) -> None:
        if len(expected_sha256) != 64 or any(c not in "0123456789abcdefABCDEF" for c in expected_sha256):
            raise ValueError("expected_sha256 must be a 64-character hexadecimal digest")
        if retrieved_at_utc.tzinfo is None or retrieved_at_utc.utcoffset() is None:
            raise ValueError("retrieved_at_utc must be timezone-aware")
        parsed_url = urlparse(upstream_source_url)
        if parsed_url.scheme != "https" or not parsed_url.netloc:
            raise ValueError("upstream_source_url must be an HTTPS URL")
        if not upstream_licence.strip():
            raise ValueError("upstream_licence must be explicitly supplied after review")
        self.path = Path(path)
        self.expected_sha256 = expected_sha256.lower()
        self.competition_metadata = competition_metadata
        self.retrieved_at_utc = retrieved_at_utc.astimezone(timezone.utc)
        self.upstream_source_url = upstream_source_url
        self.upstream_licence = upstream_licence.strip()
        self._rows: list[FootballDataCsvRow] | None = None

    def fetch_source_rows(self) -> list[FootballDataCsvRow]:
        digest = hashlib.sha256(self.path.read_bytes()).hexdigest()
        if digest != self.expected_sha256:
            raise ValueError("Football-Data.co.uk CSV SHA-256 mismatch")
        rows: list[FootballDataCsvRow] = []
        seen: set[str] = set()
        with self.path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames is None:
                raise ValueError("Football-Data.co.uk CSV is empty or has no header")
            if len(reader.fieldnames) != len(set(reader.fieldnames)):
                raise ValueError("CSV contains duplicate column names")
            missing = sorted(set(REQUIRED_COLUMNS) - set(reader.fieldnames))
            if missing:
                raise ValueError(f"CSV missing required columns: {', '.join(missing)}")
            for line, row in enumerate(reader, start=2):
                if None in row:
                    raise ValueError(f"line {line}: CSV row contains more values than the header")
                division = (row.get("Div") or "").strip()
                metadata = self.competition_metadata.get(division)
                if metadata is None:
                    raise ValueError(f"line {line}: no reviewed competition metadata for Div {division!r}")
                for key in ("competition_id", "competition_name", "country", "season"):
                    if not str(metadata.get(key) or "").strip():
                        raise ValueError(f"line {line}: competition metadata requires {key}")
                home = (row.get("HomeTeam") or "").strip()
                away = (row.get("AwayTeam") or "").strip()
                if not home or not away or home.casefold() == away.casefold():
                    raise ValueError(f"line {line}: invalid HomeTeam/AwayTeam")
                match_date = _parse_date(row.get("Date") or "", line)
                home_goals, away_goals = _score(row, "FTHG", line), _score(row, "FTAG", line)
                result = (row.get("FTR") or "").strip().upper() or None
                if result is not None and result not in {"H", "D", "A"}:
                    raise ValueError(f"line {line}: FTR must be H, D or A")
                expected_result = "H" if home_goals > away_goals else "A" if away_goals > home_goals else "D"
                if result is not None and result != expected_result:
                    raise ValueError(f"line {line}: FTR conflicts with FTHG/FTAG")
                half_home = _optional_int(row.get("HTHG"), "HTHG", line)
                half_away = _optional_int(row.get("HTAG"), "HTAG", line)
                if (half_home is None) != (half_away is None):
                    raise ValueError(f"line {line}: HTHG and HTAG must either both be present or both be blank")
                if half_home is not None and (half_home > home_goals or half_away > away_goals):
                    raise ValueError(f"line {line}: half-time score cannot exceed the full-time score")
                row_identity = f"{digest}:{line}"
                match_id = "fdu-" + hashlib.sha256(row_identity.encode("ascii")).hexdigest()[:24]
                if match_id in seen:
                    raise ValueError(f"line {line}: duplicate match identity")
                seen.add(match_id)
                stats = {
                    key: _optional_int(row.get(key), key, line)
                    for key in ("HS", "AS", "HST", "AST", "HC", "AC", "HF", "AF", "HY", "AY", "HR", "AR")
                }
                odds = {}
                for key, value in row.items():
                    if key and key.startswith(ODDS_PREFIXES) and value and value.strip():
                        odds[key] = _optional_float_text(value, key, line)
                canonical = CanonicalMatchV2(
                    match_id=match_id,
                    competition_id=metadata["competition_id"].strip(),
                    competition_name=metadata["competition_name"].strip(),
                    country=metadata["country"].strip(),
                    season=metadata["season"].strip(),
                    round=None,
                    match_date=match_date,
                    kickoff_utc=None,
                    date_precision="date",
                    home_team=home,
                    away_team=away,
                    home_goals=home_goals,
                    away_goals=away_goals,
                    source=SOURCE_ID,
                    retrieved_at_utc=self.retrieved_at_utc,
                    upstream_source="Football-Data.co.uk",
                    upstream_source_url=self.upstream_source_url,
                    upstream_licence=self.upstream_licence,
                )
                rows.append(FootballDataCsvRow(
                    canonical=canonical,
                    source_file=self.path.name,
                    source_sha256=digest,
                    source_row_number=line,
                    division_code=division,
                    kickoff_local=(row.get("Time") or "").strip() or None,
                    result_code=result,
                    half_time_home_goals=half_home,
                    half_time_away_goals=half_away,
                    statistics=stats,
                    odds=odds,
                ))
        if not rows:
            raise ValueError("Football-Data.co.uk CSV contains no settled match rows")
        self._rows = rows
        return rows

    def fetch_matches(self) -> list[CanonicalMatchV2]:
        return [row.canonical for row in self.fetch_source_rows()]

    def odds_sidecar_records(self) -> list[dict[str, object]]:
        """Return source-native odds/statistics; do not silently discard these columns."""
        rows = self._rows if self._rows is not None else self.fetch_source_rows()
        return [
            {
                "match_id": row.canonical.match_id,
                "source": SOURCE_ID,
                "source_file": row.source_file,
                "source_sha256": row.source_sha256,
                "source_row_number": row.source_row_number,
                "division_code": row.division_code,
                "kickoff_local": row.kickoff_local,
                "odds": row.odds,
                "statistics": row.statistics,
                "half_time_home_goals": row.half_time_home_goals,
                "half_time_away_goals": row.half_time_away_goals,
            }
            for row in rows
        ]


def football_data_co_uk_adapter(adapter: FootballDataCoUkCsvAdapter):
    """Return a coordinator-compatible callback bound to one verified CSV."""
    def adapt(source):
        if source.source_id != SOURCE_ID:
            raise ValueError(f"Football-Data.co.uk adapter requires source_id {SOURCE_ID!r}")
        return adapter.fetch_matches()
    return adapt

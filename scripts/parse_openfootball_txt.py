"""Conservative parser for OpenFootball Football.TXT match-result archives.

Raw date/time tokens are retained. Parsed local dates are not UTC kickoffs;
timezone and exact kickoff instant remain unknown unless separately evidenced.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
import argparse
import csv
import json
from pathlib import Path
import re

_FULL_DATE = re.compile(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{4})$")
_SHORT_DATE = re.compile(r"^(\d{1,2})[./](\d{1,2})\.?$")
_TIME = re.compile(r"^(\d{1,2}):(\d{2})$")
_MATCH = re.compile(
    r"^(?:(?P<time>\d{1,2}:\d{2})\s+)?(?P<home>.+?)\s+v\s+"
    r"(?P<away>.+?)\s+(?P<hg>\d{1,2})\s*[-:]\s*(?P<ag>\d{1,2})"
    r"(?:\s+\([^)]*\))?\s*$"
)
_MONTHS = {name: number for number, name in enumerate(
    ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1
)}


@dataclass(frozen=True, slots=True)
class ParsedMatch:
    season: str
    matchday: str | None
    raw_date: str | None
    match_date: str | None
    date_precision: str
    raw_time: str | None
    kickoff_local_time: str | None
    timezone: str | None
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int
    source_line: int


def _season_start(header: str) -> int | None:
    match = re.search(r"\b(20\d{2})\s*/\s*(20\d{2})\b", header)
    if match:
        return int(match.group(1))
    match = re.search(r"\b(20\d{2})\s*[-/]\s*(20\d{2})\b", header)
    return int(match.group(1)) if match else None


def parse_football_txt(text: str) -> tuple[str, list[ParsedMatch]]:
    """Parse recognized match rows; preserve uncertain dates/times without guessing."""
    if not isinstance(text, str):
        raise TypeError("Football.TXT content must be text")
    lines = text.splitlines()
    title = next((line[2:].strip() for line in lines if line.startswith("= ")), "")
    season_match = re.search(r"\b(20\d{2})\s*/\s*(20\d{2})\b", title)
    season = f"{season_match.group(1)}/{season_match.group(2)}" if season_match else "unknown"
    year = _season_start(title)
    current_date: date | None = None
    previous_short_month: int | None = None
    matchday: str | None = None
    records: list[ParsedMatch] = []

    for line_number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            continue
        day_match = re.match(r"^[▪•]\s*Matchday\s+(.+)$", line, re.IGNORECASE)
        if day_match:
            matchday = day_match.group(1).strip()
            continue

        full = _FULL_DATE.fullmatch(line)
        if full:
            month, day, explicit_year = full.groups()
            if month not in _MONTHS:
                continue
            try:
                current_date = date(int(explicit_year), _MONTHS[month], int(day))
            except ValueError:
                current_date = None
            continue

        short = _SHORT_DATE.fullmatch(line)
        if short and year is not None:
            day, month = map(int, short.groups())
            if not 1 <= month <= 12:
                current_date = None
                continue
            if previous_short_month is not None and month < previous_short_month:
                year += 1
            previous_short_month = month
            try:
                current_date = date(year, month, day)
            except ValueError:
                current_date = None
            continue

        parsed = _MATCH.fullmatch(line)
        if not parsed:
            continue
        raw_time = parsed.group("time")
        local_time = None
        if raw_time:
            tm = _TIME.fullmatch(raw_time)
            if tm and int(tm.group(1)) < 24 and int(tm.group(2)) < 60:
                local_time = f"{int(tm.group(1)):02d}:{int(tm.group(2)):02d}"
        records.append(ParsedMatch(
            season=season,
            matchday=matchday,
            raw_date=current_date.isoformat() if current_date else None,
            match_date=current_date.isoformat() if current_date else None,
            date_precision="day" if current_date else "unknown",
            raw_time=raw_time,
            kickoff_local_time=local_time,
            timezone=None,
            home_team=parsed.group("home").strip(),
            away_team=parsed.group("away").strip(),
            home_goals=int(parsed.group("hg")),
            away_goals=int(parsed.group("ag")),
            source_line=line_number,
        ))
    return title, records


def profile_matches(matches: list[ParsedMatch]) -> dict[str, object]:
    """Return conservative quality counts; never infer missing kickoff instants."""
    keys: dict[tuple[str, str, str, str | None], list[ParsedMatch]] = {}
    for row in matches:
        key = (row.season, row.matchday or "", row.home_team.casefold(), row.match_date)
        keys.setdefault(key, []).append(row)
    duplicate_groups = [rows for rows in keys.values() if len(rows) > 1]
    return {
        "rows": len(matches),
        "dated_rows": sum(row.match_date is not None for row in matches),
        "timed_rows": sum(row.kickoff_local_time is not None for row in matches),
        "timezone_known_rows": sum(row.timezone is not None for row in matches),
        "score_rows": sum(row.home_goals >= 0 and row.away_goals >= 0 for row in matches),
        "duplicate_candidate_groups": len(duplicate_groups),
        "strict_training_eligible_rows": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    title, matches = parse_football_txt(args.source.read_text(encoding="utf-8-sig"))
    payload = {"title": title, "profile": profile_matches(matches),
               "matches": [asdict(row) for row in matches]}
    rendered = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

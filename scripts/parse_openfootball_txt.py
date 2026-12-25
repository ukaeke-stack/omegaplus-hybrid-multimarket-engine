"""Conservative parser for OpenFootball Football.TXT result archives."""
from __future__ import annotations
from dataclasses import asdict, dataclass
from datetime import date
import argparse
import json
from pathlib import Path
import re

FULL_DATE = re.compile(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+([A-Z][a-z]{2})\s+(\d{1,2})\s+(\d{4})$")
SHORT_DATE = re.compile(r"^(\d{1,2})[./](\d{1,2})\.?$")
TIME = re.compile(r"^(\d{1,2}):(\d{2})$")
MATCH = re.compile(
    r"^(?:(?P<time>\d{1,2}:\d{2})\s+)?(?P<home>.+?)\s+v\s+"
    r"(?P<away>.+?)\s+(?P<hg>\d{1,2})\s*[-:]\s*(?P<ag>\d{1,2})"
    r"(?:\s+(?:\([^)]*\)|\[[^]]*\]))*\s*$"
)
MONTHS = {name: i for i, name in enumerate(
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

def parse_football_txt(content: str) -> tuple[str, list[ParsedMatch]]:
    if not isinstance(content, str):
        raise TypeError("Football.TXT content must be text")
    lines = content.splitlines()
    title = next((line[2:].strip() for line in lines if line.startswith("= ")), "")
    season_match = re.search(r"\b(20\d{2})\s*/\s*(20\d{2})\b", title)
    season = f"{season_match.group(1)}/{season_match.group(2)}" if season_match else "unknown"
    year = int(season_match.group(1)) if season_match else None
    current_date = None
    current_raw_date = None
    previous_short_month = None
    matchday = None
    records = []
    for line_number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line:
            continue
        md = re.match(r"^[▪•]\s*Matchday\s+(.+)$", line, re.IGNORECASE)
        if md:
            matchday = md.group(1).strip()
            continue
        full = FULL_DATE.fullmatch(line)
        if full:
            month, day, explicit_year = full.groups()
            current_raw_date = line
            try:
                current_date = date(int(explicit_year), MONTHS[month], int(day))
            except (KeyError, ValueError):
                current_date = None
            continue
        short = SHORT_DATE.fullmatch(line)
        if short and year is not None:
            day, month = map(int, short.groups())
            current_raw_date = line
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
        match = MATCH.fullmatch(line)
        if not match:
            continue
        raw_time = match.group("time")
        local_time = None
        if raw_time:
            parsed_time = TIME.fullmatch(raw_time)
            if parsed_time and int(parsed_time.group(1)) < 24 and int(parsed_time.group(2)) < 60:
                local_time = f"{int(parsed_time.group(1)):02d}:{int(parsed_time.group(2)):02d}"
        records.append(ParsedMatch(
            season, matchday, current_raw_date,
            current_date.isoformat() if current_date else None,
            "day" if current_date else "unknown", raw_time, local_time, None,
            match.group("home").strip(), match.group("away").strip(),
            int(match.group("hg")), int(match.group("ag")), line_number
        ))
    return title, records

def profile_matches(matches: list[ParsedMatch]) -> dict[str, int]:
    """Return deterministic counts; duplicate candidates are never auto-resolved."""
    groups: dict[tuple, list[tuple[int, int]]] = {}
    for row in matches:
        key = (row.season, row.matchday, row.match_date,
               row.home_team.casefold(), row.away_team.casefold())
        groups.setdefault(key, []).append((row.home_goals, row.away_goals))
    duplicate_groups = [scores for scores in groups.values() if len(scores) > 1]
    return {
        "rows": len(matches),
        "dated_rows": sum(x.match_date is not None for x in matches),
        "timed_rows": sum(x.kickoff_local_time is not None for x in matches),
        "timezone_known_rows": sum(x.timezone is not None for x in matches),
        "duplicate_candidate_groups": len(duplicate_groups),
        "duplicate_candidate_rows": sum(len(scores) for scores in duplicate_groups),
        "conflicting_duplicate_groups": sum(len(set(scores)) > 1 for scores in duplicate_groups),
        "strict_training_eligible_rows": 0,
    }

def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("source", type=Path)
    cli.add_argument("--output", type=Path)
    args = cli.parse_args()
    title, matches = parse_football_txt(args.source.read_text(encoding="utf-8-sig"))
    result = {"title": title, "profile": profile_matches(matches),
              "matches": [asdict(x) for x in matches]}
    rendered = json.dumps(result, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.write_text(rendered, encoding="utf-8")
    else:
        print(rendered, end="")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())

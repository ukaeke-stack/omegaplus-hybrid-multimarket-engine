"""Parser for OpenFootball's Football.TXT historical match files.

The source commonly records local kickoff times without an IANA timezone. This
parser preserves the wall-clock value and deliberately does not convert it to
UTC or create canonical MatchRecord objects.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime
import hashlib
import re

_DATE_HEADER = re.compile(
    r"^#\\s*Date\\s+.*?([A-Z][a-z]{2}\\s+[A-Z][a-z]{2}\\s+\\d{1,2}\\s+\\d{4})\\s+-\\s+"
    r"([A-Z][a-z]{2}\\s+[A-Z][a-z]{2}\\s+\\d{1,2}\\s+\\d{4})",
    re.MULTILINE,
)
_DATE_WITH_YEAR = re.compile(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\\s+[A-Z][a-z]{2}\\s+\\d{1,2}\\s+\\d{4}$")
_DATE_WITHOUT_YEAR = re.compile(r"^(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)\\s+[A-Z][a-z]{2}\\s+\\d{1,2}$")
_DOT_DATE = re.compile(r"^\\d{1,2}\\.\\d{1,2}\\.$")
_MATCH = re.compile(
    r"^(?:(?P<time>\\d{1,2}:\\d{2})\\s+)?"
    r"(?P<home>.+?)\\s+v\\s+(?P<away>.+?)\\s+"
    r"(?P<hg>\\d+)\\s*-\\s*(?P<ag>\\d+)"
    r"(?:\\s+\\((?P<ht_hg>\\d+)\\s*-\\s*(?P<ht_ag>\\d+)\\))?$"
)


@dataclass(frozen=True, slots=True)
class FootballTxtMatch:
    match_id: str
    competition: str
    kickoff_local: str
    kickoff_time_precision: str
    timezone_status: str
    home_team: str
    away_team: str
    home_goals: int
    away_goals: int
    half_time_home_goals: int | None
    half_time_away_goals: int | None
    source_id: str
    source_path: str
    source_line: int


@dataclass(frozen=True, slots=True)
class FootballTxtParseReport:
    competition: str
    parsed_matches: tuple[FootballTxtMatch, ...]
    ignored_scoreless_or_unsettled_rows: int
    date_rows: int


def _date_from_line(value: str, current_year: int | None) -> date | None:
    value = value.strip()
    if _DATE_WITH_YEAR.fullmatch(value):
        return datetime.strptime(value, "%a %b %d %Y").date()
    if _DATE_WITHOUT_YEAR.fullmatch(value):
        if current_year is None:
            return None
        parsed = datetime.strptime(value, "%a %b %d").date()
        return parsed.replace(year=current_year)
    if _DOT_DATE.fullmatch(value):
        if current_year is None:
            return None
        day, month = (int(part) for part in value[:-1].split("."))
        return date(current_year, month, day)
    return None


def _initial_year(text: str) -> int | None:
    match = _DATE_HEADER.search(text)
    if not match:
        return None
    return datetime.strptime(match.group(1), "%a %b %d %Y").year


def parse_football_txt(
    text: str,
    *,
    source_id: str,
    source_path: str,
) -> FootballTxtParseReport:
    """Parse settled score rows while retaining source-local date/time semantics.

    Fixtures without scores and rows marked abandoned/postponed/cancelled are
    not emitted as results. No timezone or missing kickoff time is fabricated.
    """
    if not source_id.strip() or not source_path.strip():
        raise ValueError("source_id and source_path are required")

    competition = "Unknown competition"
    for line in text.splitlines():
        if line.startswith("="):
            competition = line[1:].strip() or competition
            break

    current_date: date | None = None
    current_year = _initial_year(text)
    previous_month: int | None = None
    date_rows = 0
    ignored = 0
    matches: list[FootballTxtMatch] = []

    for line_number, raw in enumerate(text.splitlines(), start=1):
        stripped = raw.strip()
        if not stripped or stripped.startswith("#") or stripped.startswith("="):
            continue
        if stripped.startswith("▪"):
            continue

        parsed_date = _date_from_line(stripped, current_year)
        if parsed_date is not None:
            if current_year is not None and previous_month is not None:
                if previous_month >= 10 and parsed_date.month <= 3 and parsed_date.year == current_year:
                    parsed_date = parsed_date.replace(year=current_year + 1)
            current_date = parsed_date
            current_year = parsed_date.year
            previous_month = parsed_date.month
            date_rows += 1
            continue

        row = _MATCH.fullmatch(stripped)
        if row is None:
            # Match-looking rows without a settled score (e.g. fixtures,
            # postponed or abandoned matches) are deliberately not results.
            if re.search(r"\\s+v\\s+", stripped):
                ignored += 1
            continue
        if current_date is None:
            ignored += 1
            continue

        kickoff_time = row.group("time")
        local_stamp = current_date.isoformat()
        if kickoff_time:
            hour, minute = (int(part) for part in kickoff_time.split(":"))
            if hour > 23 or minute > 59:
                ignored += 1
                continue
            local_stamp += f"T{hour:02d}:{minute:02d}"
        home = row.group("home").strip()
        away = row.group("away").strip()
        hg, ag = int(row.group("hg")), int(row.group("ag"))
        stable_key = "|".join(
            (source_id, source_path, str(line_number), local_stamp, home, away, str(hg), str(ag))
        )
        match_id = hashlib.sha256(stable_key.encode("utf-8")).hexdigest()
        ht_hg = row.group("ht_hg")
        ht_ag = row.group("ht_ag")
        matches.append(
            FootballTxtMatch(
                match_id=match_id,
                competition=competition,
                kickoff_local=local_stamp,
                kickoff_time_precision="minute" if kickoff_time else "date",
                timezone_status="unknown_source_local_timezone",
                home_team=home,
                away_team=away,
                home_goals=hg,
                away_goals=ag,
                half_time_home_goals=int(ht_hg) if ht_hg is not None else None,
                half_time_away_goals=int(ht_ag) if ht_ag is not None else None,
                source_id=source_id,
                source_path=source_path,
                source_line=line_number,
            )
        )

    return FootballTxtParseReport(
        competition=competition,
        parsed_matches=tuple(matches),
        ignored_scoreless_or_unsettled_rows=ignored,
        date_rows=date_rows,
    )


def match_to_dict(match: FootballTxtMatch) -> dict[str, object]:
    """Return a JSON-serializable representation of a parsed source row."""
    return asdict(match)

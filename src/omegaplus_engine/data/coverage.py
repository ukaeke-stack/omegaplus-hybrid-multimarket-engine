"""Competition-season coverage summaries for historical datasets.

Season labels are derived from kickoff month and an explicitly configured
season start month. This module reports observed records only; it does not
claim that a season is complete.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import datetime

from omegaplus_engine.data.ingest import MatchRecord


@dataclass(frozen=True, slots=True)
class SeasonCoverage:
    competition: str
    season: str
    match_count: int
    source_counts: dict[str, int]
    first_kickoff: datetime
    last_kickoff: datetime


def season_label(kickoff: datetime, season_start_month: int = 7) -> str:
    """Return a stable YYYY-YY season label for a configured start month."""
    if not 1 <= season_start_month <= 12:
        raise ValueError("season_start_month must be between 1 and 12")
    start_year = kickoff.year if kickoff.month >= season_start_month else kickoff.year - 1
    return f"{start_year}-{(start_year + 1) % 100:02d}"


def summarize_season_coverage(
    records: list[MatchRecord], season_start_month: int = 7
) -> tuple[SeasonCoverage, ...]:
    """Summarize observed coverage by competition and season."""
    groups: dict[tuple[str, str], list[MatchRecord]] = {}
    for record in records:
        key = (record.competition, season_label(record.kickoff_utc, season_start_month))
        groups.setdefault(key, []).append(record)

    summaries = []
    for (competition, season), group in sorted(groups.items()):
        summaries.append(
            SeasonCoverage(
                competition=competition,
                season=season,
                match_count=len(group),
                source_counts=dict(sorted(Counter(r.source for r in group).items())),
                first_kickoff=min(r.kickoff_utc for r in group),
                last_kickoff=max(r.kickoff_utc for r in group),
            )
        )
    return tuple(summaries)

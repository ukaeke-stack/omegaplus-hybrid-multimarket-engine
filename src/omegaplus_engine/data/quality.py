"""Dataset quality checks and coverage summaries."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord


@dataclass(frozen=True, slots=True)
class DatasetQualityReport:
    row_count: int
    unique_match_ids: int
    duplicate_fixture_groups: int
    conflicting_fixture_groups: int
    competition_count: int
    team_count: int
    source_counts: dict[str, int]
    competition_counts: dict[str, int]
    over_2_5_count: int
    over_2_5_rate: float | None
    earliest_kickoff: datetime | None
    latest_kickoff: datetime | None

    @property
    def has_conflicts(self) -> bool:
        return self.conflicting_fixture_groups > 0


def fixture_key(record: MatchRecord) -> tuple:
    """Build a conservative fixture identity; do not infer cross-provider IDs."""
    return (
        record.kickoff_utc,
        record.competition.casefold().strip(),
        record.home_team.casefold().strip(),
        record.away_team.casefold().strip(),
    )


def audit_dataset(records: Iterable[MatchRecord]) -> DatasetQualityReport:
    """Summarize coverage and identify repeated or contradictory fixture rows.

    A repeated fixture key is not automatically discarded: source disagreement
    must be resolved explicitly rather than silently choosing a result.
    """
    rows = list(records)
    fixture_rows: dict[tuple, list[MatchRecord]] = defaultdict(list)
    for record in rows:
        fixture_rows[fixture_key(record)].append(record)

    duplicate_groups = 0
    conflicting_groups = 0
    for group in fixture_rows.values():
        if len(group) > 1:
            duplicate_groups += 1
            outcomes = {(item.home_goals, item.away_goals) for item in group}
            if len(outcomes) > 1:
                conflicting_groups += 1

    source_counts = dict(sorted(Counter(r.source for r in rows).items()))
    competition_counts = dict(
        sorted(Counter(r.competition for r in rows).items())
    )
    over_count = sum(record.over_2_5 for record in rows)
    kickoffs = [record.kickoff_utc for record in rows]

    return DatasetQualityReport(
        row_count=len(rows),
        unique_match_ids=len({record.match_id for record in rows}),
        duplicate_fixture_groups=duplicate_groups,
        conflicting_fixture_groups=conflicting_groups,
        competition_count=len({record.competition for record in rows}),
        team_count=len({
            team for record in rows
            for team in (record.home_team, record.away_team)
        }),
        source_counts=source_counts,
        competition_counts=competition_counts,
        over_2_5_count=over_count,
        over_2_5_rate=(over_count / len(rows)) if rows else None,
        earliest_kickoff=min(kickoffs) if kickoffs else None,
        latest_kickoff=max(kickoffs) if kickoffs else None,
    )
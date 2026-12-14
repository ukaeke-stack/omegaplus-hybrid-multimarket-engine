"""Dataset quality checks and coverage summaries."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord


@dataclass(frozen=True, slots=True)
class FixtureConflict:
    """Auditable details for one fixture key with disagreeing source outcomes."""

    kickoff_utc: datetime
    competition: str
    home_team: str
    away_team: str
    source_match_ids: tuple[str, ...]
    source_outcomes: tuple[tuple[str, int, int], ...]


@dataclass(frozen=True, slots=True)
class DatasetQualityReport:
    row_count: int
    unique_match_ids: int
    unique_fixture_count: int
    duplicate_fixture_groups: int
    conflicting_fixture_groups: int
    conflict_details: tuple[FixtureConflict, ...]
    competition_count: int
    team_count: int
    source_counts: dict[str, int]
    competition_counts: dict[str, int]
    over_2_5_count: int
    over_2_5_rate: float | None
    over_2_5_eligible_fixture_count: int
    over_2_5_conflicted_fixture_count: int
    over_2_5_fixture_rate: float | None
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
    """Summarize source rows and fixture-level outcome consistency.

    Row-level Over 2.5 rate is retained for backward compatibility but can be
    distorted by duplicated provider records. Fixture-level rate collapses
    agreeing duplicate rows and excludes conflicting fixtures from its
    denominator; excluded conflicts are reported separately.
    """
    rows = list(records)
    fixture_rows: dict[tuple, list[MatchRecord]] = defaultdict(list)
    for record in rows:
        fixture_rows[fixture_key(record)].append(record)

    duplicate_groups = 0
    conflicts: list[FixtureConflict] = []
    eligible_fixture_outcomes: list[bool] = []
    for key, group in fixture_rows.items():
        if len(group) > 1:
            duplicate_groups += 1
        outcomes = {(item.home_goals, item.away_goals) for item in group}
        if len(outcomes) > 1:
            conflicts.append(
                FixtureConflict(
                    kickoff_utc=group[0].kickoff_utc,
                    competition=group[0].competition,
                    home_team=group[0].home_team,
                    away_team=group[0].away_team,
                    source_match_ids=tuple(sorted(item.match_id for item in group)),
                    source_outcomes=tuple(sorted(
                        (item.source, item.home_goals, item.away_goals)
                        for item in group
                    )),
                )
            )
        else:
            home_goals, away_goals = next(iter(outcomes))
            eligible_fixture_outcomes.append(home_goals + away_goals >= 3)

    source_counts = dict(sorted(Counter(r.source for r in rows).items()))
    competition_counts = dict(sorted(Counter(r.competition for r in rows).items()))
    over_count = sum(record.over_2_5 for record in rows)
    kickoffs = [record.kickoff_utc for record in rows]
    fixture_rate = (
        sum(eligible_fixture_outcomes) / len(eligible_fixture_outcomes)
        if eligible_fixture_outcomes else None
    )

    return DatasetQualityReport(
        row_count=len(rows),
        unique_match_ids=len({record.match_id for record in rows}),
        unique_fixture_count=len(fixture_rows),
        duplicate_fixture_groups=duplicate_groups,
        conflicting_fixture_groups=len(conflicts),
        conflict_details=tuple(sorted(
            conflicts,
            key=lambda item: (
                item.kickoff_utc, item.competition, item.home_team, item.away_team
            ),
        )),
        competition_count=len({record.competition for record in rows}),
        team_count=len({
            team for record in rows for team in (record.home_team, record.away_team)
        }),
        source_counts=source_counts,
        competition_counts=competition_counts,
        over_2_5_count=over_count,
        over_2_5_rate=(over_count / len(rows)) if rows else None,
        over_2_5_eligible_fixture_count=len(eligible_fixture_outcomes),
        over_2_5_conflicted_fixture_count=len(conflicts),
        over_2_5_fixture_rate=fixture_rate,
        earliest_kickoff=min(kickoffs) if kickoffs else None,
        latest_kickoff=max(kickoffs) if kickoffs else None,
    )

"""Coverage and integrity profiling for canonical match schema v2.

This audit describes the supplied rows. It cannot infer missing fixtures from
absence alone and never deduplicates or silently resolves score conflicts.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date
from typing import Iterable

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2


def _normal(value: str) -> str:
    return " ".join(value.casefold().split())


def _fixture_key(record: CanonicalMatchV2) -> tuple:
    # Date-level grouping deliberately catches potential duplicates across
    # date-only and timestamped copies; it can also flag same-day doubleheaders.
    return (
        record.competition_id.strip().casefold(),
        record.match_date,
        _normal(record.home_team),
        _normal(record.away_team),
    )


@dataclass(frozen=True, slots=True)
class V2DatasetQualityReport:
    row_count: int
    unique_match_ids: int
    duplicate_match_id_count: int
    same_day_fixture_groups: int
    conflicting_fixture_groups: int
    conflicting_fixtures: list[dict[str, object]]
    competition_count: int
    country_count: int
    season_count: int
    team_count: int
    date_only_count: int
    timestamp_count: int
    over_2_5_count: int
    over_2_5_rate: float | None
    earliest_match_date: date | None
    latest_match_date: date | None
    competition_counts: dict[str, int]
    country_counts: dict[str, int]
    season_counts: dict[str, int]
    licence_counts: dict[str, int]
    date_precision_counts: dict[str, int]

    @property
    def has_score_conflicts(self) -> bool:
        return self.conflicting_fixture_groups > 0

    def to_dict(self) -> dict:
        return {
            "row_count": self.row_count,
            "unique_match_ids": self.unique_match_ids,
            "duplicate_match_id_count": self.duplicate_match_id_count,
            "same_day_fixture_groups": self.same_day_fixture_groups,
            "conflicting_fixture_groups": self.conflicting_fixture_groups,
            "conflicting_fixtures": self.conflicting_fixtures,
            "competition_count": self.competition_count,
            "country_count": self.country_count,
            "season_count": self.season_count,
            "team_count": self.team_count,
            "date_only_count": self.date_only_count,
            "timestamp_count": self.timestamp_count,
            "over_2_5_count": self.over_2_5_count,
            "over_2_5_rate": self.over_2_5_rate,
            "earliest_match_date": self.earliest_match_date.isoformat() if self.earliest_match_date else None,
            "latest_match_date": self.latest_match_date.isoformat() if self.latest_match_date else None,
            "competition_counts": dict(sorted(self.competition_counts.items())),
            "country_counts": dict(sorted(self.country_counts.items())),
            "season_counts": dict(sorted(self.season_counts.items())),
            "licence_counts": dict(sorted(self.licence_counts.items())),
            "date_precision_counts": dict(sorted(self.date_precision_counts.items())),
            "coverage_warning": (
                "Counts describe supplied rows only; absent fixtures and season gaps "
                "cannot be inferred without an independent expected-fixture inventory."
            ),
        }


def audit_v2_dataset(records: Iterable[CanonicalMatchV2]) -> V2DatasetQualityReport:
    """Profile v2 data and flag repeated fixture candidates and score conflicts."""
    rows = tuple(records)
    id_counts = Counter(record.match_id for record in rows)
    fixture_groups: dict[tuple, list[CanonicalMatchV2]] = defaultdict(list)
    for record in rows:
        fixture_groups[_fixture_key(record)].append(record)

    same_day_groups = 0
    conflicting_groups = 0
    conflicting_fixtures: list[dict[str, object]] = []
    for key, group in sorted(fixture_groups.items(), key=lambda item: item[0]):
        if len(group) > 1:
            same_day_groups += 1
            if len({(item.home_goals, item.away_goals) for item in group}) > 1:
                conflicting_groups += 1
                conflicting_fixtures.append({
                    "competition_id": key[0],
                    "match_date": key[1].isoformat(),
                    "home_team": group[0].home_team,
                    "away_team": group[0].away_team,
                    "records": [
                        {
                            "match_id": item.match_id,
                            "season": item.season,
                            "round": item.round,
                            "home_goals": item.home_goals,
                            "away_goals": item.away_goals,
                        }
                        for item in sorted(group, key=lambda record: record.match_id)
                    ],
                })

    competitions = Counter(record.competition_id for record in rows)
    countries = Counter(record.country for record in rows)
    seasons = Counter(
        f"{record.competition_id}:{record.season}" for record in rows
    )
    licences = Counter(record.upstream_licence for record in rows)
    precisions = Counter(record.date_precision for record in rows)
    teams = {
        team.strip().casefold()
        for record in rows for team in (record.home_team, record.away_team)
    }
    over_count = sum(record.over_2_5 for record in rows)
    dates = [record.match_date for record in rows]

    return V2DatasetQualityReport(
        row_count=len(rows),
        unique_match_ids=len(id_counts),
        duplicate_match_id_count=sum(count - 1 for count in id_counts.values() if count > 1),
        same_day_fixture_groups=same_day_groups,
        conflicting_fixture_groups=conflicting_groups,
        conflicting_fixtures=conflicting_fixtures,
        competition_count=len(competitions),
        country_count=len(countries),
        season_count=len(seasons),
        team_count=len(teams),
        date_only_count=precisions.get("date", 0),
        timestamp_count=precisions.get("timestamp", 0),
        over_2_5_count=over_count,
        over_2_5_rate=(over_count / len(rows)) if rows else None,
        earliest_match_date=min(dates) if dates else None,
        latest_match_date=max(dates) if dates else None,
        competition_counts=dict(competitions),
        country_counts=dict(countries),
        season_counts=dict(seasons),
        licence_counts=dict(licences),
        date_precision_counts=dict(precisions),
    )

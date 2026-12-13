"""Conservative reconciliation of provider fixtures against canonical records."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Iterable

from omegaplus_engine.data.competition_identity import CompetitionIdentityCrosswalk
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.season_identity import SeasonIdentityCrosswalk
from omegaplus_engine.data.team_identity import TeamIdentityCrosswalk


@dataclass(frozen=True, slots=True)
class FixtureReconciliation:
    provider_match_id: str
    status: str
    canonical_match_id: str | None
    candidate_count: int
    detail: str


def _teams(record: CanonicalMatchV2, provider: str, crosswalk: TeamIdentityCrosswalk):
    home = crosswalk.resolve(provider, record.home_team)
    away = crosswalk.resolve(provider, record.away_team)
    if home.status != "matched" or away.status != "matched":
        return None
    if home.canonical_team_id == away.canonical_team_id:
        return None
    return home.canonical_team_id, away.canonical_team_id


def _competition_id(
    record: CanonicalMatchV2,
    provider: str,
    crosswalk: CompetitionIdentityCrosswalk | None,
) -> str | None:
    if crosswalk is None:
        return record.competition_id
    result = crosswalk.resolve(provider, record.competition_name)
    return result.canonical_competition_id if result.status == "matched" else None


def _season_id(
    record: CanonicalMatchV2,
    provider: str,
    competition_id: str,
    crosswalk: SeasonIdentityCrosswalk | None,
) -> str | None:
    if crosswalk is None:
        return record.season
    result = crosswalk.resolve(
        provider, competition_id, record.season, record.match_date
    )
    return result.canonical_season_id if result.status == "matched" else None


def reconcile_provider_fixtures(
    canonical_records: Iterable[CanonicalMatchV2],
    provider_records: Iterable[CanonicalMatchV2],
    *,
    provider: str,
    canonical_provider: str,
    crosswalk: TeamIdentityCrosswalk,
    competition_crosswalk: CompetitionIdentityCrosswalk | None = None,
    season_crosswalk: SeasonIdentityCrosswalk | None = None,
    kickoff_tolerance: timedelta = timedelta(minutes=180),
) -> tuple[FixtureReconciliation, ...]:
    """Match fixtures using reviewed identities; never fuzzy-match or auto-merge.

    Optional competition and season crosswalks resolve provider-specific labels
    into canonical IDs. Without a season crosswalk, exact season labels are
    retained for backward compatibility. Unknown aliases are quarantined.
    """
    if kickoff_tolerance < timedelta(0):
        raise ValueError("kickoff_tolerance cannot be negative")
    canonical = tuple(canonical_records)
    incoming = tuple(provider_records)
    if len({r.match_id for r in canonical}) != len(canonical):
        raise ValueError("canonical records contain duplicate match_id values")
    if len({r.match_id for r in incoming}) != len(incoming):
        raise ValueError("provider records contain duplicate match_id values")

    indexed: dict[tuple, list[CanonicalMatchV2]] = {}
    reversed_indexed: dict[tuple, list[CanonicalMatchV2]] = {}
    for row in canonical:
        competition_id = _competition_id(row, canonical_provider, competition_crosswalk)
        teams = _teams(row, canonical_provider, crosswalk)
        if competition_id is None or teams is None:
            continue
        season_id = _season_id(row, canonical_provider, competition_id, season_crosswalk)
        if season_id is None:
            continue
        base = (competition_id, season_id, row.match_date)
        indexed.setdefault((*base, *teams), []).append(row)
        reversed_indexed.setdefault((*base, teams[1], teams[0]), []).append(row)

    results = []
    for row in sorted(incoming, key=lambda item: item.match_id):
        competition_id = _competition_id(row, provider, competition_crosswalk)
        if competition_id is None:
            results.append(FixtureReconciliation(
                row.match_id, "unresolved_competition_identity", None, 0,
                "Competition name has no reviewed provider alias.",
            ))
            continue
        season_id = _season_id(row, provider, competition_id, season_crosswalk)
        if season_id is None:
            results.append(FixtureReconciliation(
                row.match_id, "unresolved_season_identity", None, 0,
                "Season label is unmapped or match date is outside its reviewed season window.",
            ))
            continue
        teams = _teams(row, provider, crosswalk)
        if teams is None:
            results.append(FixtureReconciliation(
                row.match_id, "unresolved_team_identity", None, 0,
                "One or both team names lack an explicit provider alias.",
            ))
            continue
        base = (competition_id, season_id, row.match_date)
        candidates = indexed.get((*base, *teams), [])
        if len(candidates) > 1:
            results.append(FixtureReconciliation(
                row.match_id, "ambiguous", None, len(candidates),
                "Multiple canonical fixtures share competition, season, date and team identities.",
            ))
            continue
        if not candidates:
            reversed_candidates = reversed_indexed.get((*base, *teams), [])
            if reversed_candidates:
                results.append(FixtureReconciliation(
                    row.match_id, "home_away_conflict", None, len(reversed_candidates),
                    "Teams match only when home and away positions are reversed.",
                ))
            else:
                results.append(FixtureReconciliation(
                    row.match_id, "unmatched", None, 0,
                    "No canonical fixture matches competition, season, date and team identities.",
                ))
            continue

        candidate = candidates[0]
        if row.kickoff_utc is not None and candidate.kickoff_utc is not None:
            delta = abs(row.kickoff_utc - candidate.kickoff_utc)
            if delta > kickoff_tolerance:
                results.append(FixtureReconciliation(
                    row.match_id, "kickoff_conflict", candidate.match_id, 1,
                    f"Kickoff timestamps differ by {int(delta.total_seconds() // 60)} minutes.",
                ))
                continue
        if (row.home_goals, row.away_goals) != (
            candidate.home_goals, candidate.away_goals
        ):
            results.append(FixtureReconciliation(
                row.match_id, "result_conflict", candidate.match_id, 1,
                "Fixture identity is unique, but provider full-time scores disagree.",
            ))
            continue
        results.append(FixtureReconciliation(
            row.match_id, "matched", candidate.match_id, 1,
            "Unique fixture identity, compatible kickoff and identical full-time score.",
        ))
    return tuple(results)

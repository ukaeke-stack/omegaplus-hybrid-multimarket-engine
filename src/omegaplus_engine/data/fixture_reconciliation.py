"""Conservative reconciliation of provider fixtures against canonical records."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Iterable

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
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


def reconcile_provider_fixtures(
    canonical_records: Iterable[CanonicalMatchV2],
    provider_records: Iterable[CanonicalMatchV2],
    *,
    provider: str,
    canonical_provider: str,
    crosswalk: TeamIdentityCrosswalk,
    kickoff_tolerance: timedelta = timedelta(minutes=180),
) -> tuple[FixtureReconciliation, ...]:
    """Match provider fixtures to canonical records without fuzzy acceptance.

    Competition ID, season, UTC match date and explicit team IDs must agree.
    Reversed home/away order, kickoff differences and score disagreements are
    reported separately. Date-only records cannot validate kickoff time.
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
        teams = _teams(row, canonical_provider, crosswalk)
        if teams is None:
            continue
        base = (row.competition_id, row.season, row.match_date)
        indexed.setdefault((*base, *teams), []).append(row)
        reversed_indexed.setdefault((*base, teams[1], teams[0]), []).append(row)

    results = []
    for row in sorted(incoming, key=lambda item: item.match_id):
        teams = _teams(row, provider, crosswalk)
        if teams is None:
            results.append(FixtureReconciliation(
                row.match_id, "unresolved_team_identity", None, 0,
                "One or both team names lack an explicit provider alias.",
            ))
            continue
        base = (row.competition_id, row.season, row.match_date)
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

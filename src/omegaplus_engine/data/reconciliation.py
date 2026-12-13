"""Conservative cross-provider fixture reconciliation.

Only exact, reviewed team/competition identities and kickoff proximity are used.
No fuzzy matching, score-based matching, or home/away reversal is permitted.
"""
from __future__ import annotations
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Iterable
from omegaplus_engine.data.competition_mapping import CompetitionMapping
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.team_mapping import TeamMapping

@dataclass(frozen=True, slots=True)
class FixturePair:
    left: MatchRecord
    right: MatchRecord
    kickoff_delta_seconds: float
    score_conflict: bool

@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    matched: tuple[FixturePair, ...]
    ambiguous_left_ids: tuple[str, ...]
    ambiguous_right_ids: tuple[str, ...]
    unmatched_left_ids: tuple[str, ...]
    unmatched_right_ids: tuple[str, ...]
    score_conflict_pairs: tuple[FixturePair, ...]

def _identity(value: str) -> str:
    """Normalize case and separators only; this is not fuzzy similarity."""
    return re.sub(r"[^a-z0-9]+", "", value.casefold())

def reconcile_provider_records(
    left_records: Iterable[MatchRecord],
    right_records: Iterable[MatchRecord],
    *,
    team_mapping: TeamMapping | None = None,
    competition_mapping: CompetitionMapping | None = None,
    kickoff_tolerance: timedelta = timedelta(minutes=15),
) -> ReconciliationResult:
    """Pair only sole one-to-one candidates; retain all provider source IDs."""
    if kickoff_tolerance < timedelta(0):
        raise ValueError("kickoff_tolerance cannot be negative")
    left, right = tuple(left_records), tuple(right_records)
    mapping = team_mapping or TeamMapping()
    competition_aliases = competition_mapping or CompetitionMapping()

    def key(record: MatchRecord) -> tuple[str, str, str]:
        canonical_competition = competition_aliases.resolve(
            record.competition, provider=record.source
        )
        competition = _identity(canonical_competition)
        home = mapping.resolve(record.home_team, provider=record.source, competition=record.competition)
        away = mapping.resolve(record.away_team, provider=record.source, competition=record.competition)
        return competition, _identity(home), _identity(away)

    left_keys, right_keys = [key(r) for r in left], [key(r) for r in right]
    tolerance = kickoff_tolerance.total_seconds()
    candidates = {i: [] for i in range(len(left))}
    reverse = {j: [] for j in range(len(right))}
    for i, lrec in enumerate(left):
        for j, rrec in enumerate(right):
            if left_keys[i] != right_keys[j]:
                continue
            if abs((lrec.kickoff_utc - rrec.kickoff_utc).total_seconds()) <= tolerance:
                candidates[i].append(j)
                reverse[j].append(i)

    matched, ambiguous_left, ambiguous_right = [], set(), set()
    for i, possible in candidates.items():
        if not possible:
            continue
        if len(possible) != 1:
            ambiguous_left.add(i)
            ambiguous_right.update(possible)
            continue
        j = possible[0]
        if len(reverse[j]) != 1:
            ambiguous_left.update(reverse[j])
            ambiguous_right.add(j)
            continue
        lrec, rrec = left[i], right[j]
        conflict = (lrec.home_goals, lrec.away_goals) != (rrec.home_goals, rrec.away_goals)
        matched.append(FixturePair(
            left=lrec, right=rrec,
            kickoff_delta_seconds=abs((lrec.kickoff_utc-rrec.kickoff_utc).total_seconds()),
            score_conflict=conflict,
        ))

    matched_left = {p.left.match_id for p in matched}
    matched_right = {p.right.match_id for p in matched}
    return ReconciliationResult(
        matched=tuple(matched),
        ambiguous_left_ids=tuple(sorted(left[i].match_id for i in ambiguous_left)),
        ambiguous_right_ids=tuple(sorted(right[j].match_id for j in ambiguous_right)),
        unmatched_left_ids=tuple(sorted(r.match_id for i, r in enumerate(left)
            if r.match_id not in matched_left and i not in ambiguous_left)),
        unmatched_right_ids=tuple(sorted(r.match_id for j, r in enumerate(right)
            if r.match_id not in matched_right and j not in ambiguous_right)),
        score_conflict_pairs=tuple(p for p in matched if p.score_conflict),
    )

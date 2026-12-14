"""Immutable decisions for resolving conflicting outcomes for one fixture.

This is a deterministic research boundary, not an authentication system.
A trusted API layer must inject reviewer_subject; the value alone is not proof
of identity or authorization.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Iterable

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.quality import fixture_key


@dataclass(frozen=True, slots=True)
class FixtureIdentity:
    kickoff_utc: datetime
    competition: str
    home_team: str
    away_team: str

    @classmethod
    def from_record(cls, record: MatchRecord) -> "FixtureIdentity":
        return cls(record.kickoff_utc, record.competition.casefold().strip(),
                   record.home_team.casefold().strip(), record.away_team.casefold().strip())


@dataclass(frozen=True, slots=True)
class ResolutionDecision:
    decision_id: str
    fixture: FixtureIdentity
    selected_match_id: str
    reviewer_subject: str
    decided_at_utc: datetime
    rationale: str
    supersedes_decision_id: str | None = None

    def __post_init__(self) -> None:
        for name in ("decision_id", "selected_match_id", "reviewer_subject", "rationale"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        timestamp = self.decided_at_utc
        if timestamp.tzinfo is None or timestamp.utcoffset() is None:
            raise ValueError("decided_at_utc must include a timezone")
        if timestamp.utcoffset().total_seconds() != 0:
            raise ValueError("decided_at_utc must be expressed in UTC")
        if self.supersedes_decision_id is not None and not self.supersedes_decision_id.strip():
            raise ValueError("supersedes_decision_id cannot be blank")


@dataclass(frozen=True, slots=True)
class ConflictResolutionResult:
    records: tuple[MatchRecord, ...]
    unresolved_fixtures: tuple[FixtureIdentity, ...]
    applied_decision_ids: tuple[str, ...]


def reconcile_conflicts(
    records: Iterable[MatchRecord],
    decisions: Iterable[ResolutionDecision] = (),
) -> ConflictResolutionResult:
    """Return canonical rows; omit unresolved conflicts and preserve source rows.

    Agreeing duplicate records collapse to the lexicographically smallest
    match_id. Conflicting outcomes require a decision selecting exactly one
    original row. Superseding decisions form a single append-only history chain.
    """
    groups: dict[tuple, list[MatchRecord]] = defaultdict(list)
    identities: dict[tuple, FixtureIdentity] = {}
    for record in records:
        key = fixture_key(record)
        groups[key].append(record)
        identities[key] = FixtureIdentity.from_record(record)

    history_by_key: dict[tuple, list[ResolutionDecision]] = defaultdict(list)
    all_ids: dict[str, ResolutionDecision] = {}
    for decision in decisions:
        if decision.decision_id in all_ids:
            raise ValueError(f"duplicate decision_id: {decision.decision_id}")
        all_ids[decision.decision_id] = decision
        key = (decision.fixture.kickoff_utc, decision.fixture.competition,
               decision.fixture.home_team, decision.fixture.away_team)
        if key not in groups:
            raise ValueError("decision references a fixture absent from the dataset")
        history_by_key[key].append(decision)

    latest: dict[tuple, ResolutionDecision] = {}
    for key, history in history_by_key.items():
        superseded: set[str] = set()
        for item in history:
            prior_id = item.supersedes_decision_id
            if prior_id is None:
                continue
            prior = all_ids.get(prior_id)
            if prior is None or prior not in history:
                raise ValueError("superseded decision must exist for the same fixture")
            if prior.decided_at_utc >= item.decided_at_utc:
                raise ValueError("superseding decision must have a later timestamp")
            if prior_id in superseded:
                raise ValueError("a decision cannot be superseded more than once")
            superseded.add(prior_id)
        terminals = [item for item in history if item.decision_id not in superseded]
        if len(terminals) != 1:
            raise ValueError("decision history must form one unambiguous supersession chain")
        latest[key] = terminals[0]

    accepted: list[MatchRecord] = []
    unresolved: list[FixtureIdentity] = []
    applied: list[str] = []
    for key, group in groups.items():
        outcomes = {(row.home_goals, row.away_goals) for row in group}
        if len(outcomes) == 1:
            accepted.append(min(group, key=lambda row: row.match_id))
            continue
        decision = latest.get(key)
        if decision is None:
            unresolved.append(identities[key])
            continue
        matches = [row for row in group if row.match_id == decision.selected_match_id]
        if len(matches) != 1:
            raise ValueError("selected_match_id must identify exactly one row in the conflicted fixture")
        accepted.append(matches[0])
        applied.append(decision.decision_id)

    accepted.sort(key=lambda row: (row.kickoff_utc, row.competition.casefold(),
                                   row.home_team.casefold(), row.away_team.casefold()))
    unresolved.sort(key=lambda item: (item.kickoff_utc, item.competition,
                                      item.home_team, item.away_team))
    return ConflictResolutionResult(tuple(accepted), tuple(unresolved), tuple(sorted(applied)))

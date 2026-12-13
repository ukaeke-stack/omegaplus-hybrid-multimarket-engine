"""Leakage-safe rolling-origin forecast generation.

The predictor receives only prior MatchRecord objects and a fixture context that
contains no score or settled target. All fixtures sharing a kickoff timestamp
are evaluated against the same strictly earlier history.
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from omegaplus_engine.data.ingest import MatchRecord


@dataclass(frozen=True, slots=True)
class FixtureContext:
    """Pre-match fields only; deliberately excludes goals and settled labels."""

    match_id: str
    kickoff_utc: datetime
    competition: str
    home_team: str
    away_team: str


@dataclass(frozen=True, slots=True)
class WalkForwardForecast:
    match_id: str
    kickoff_utc: datetime
    training_rows: int
    actual_home_goals: int
    actual_away_goals: int
    probabilities: Mapping[str, Any]


Predictor = Callable[
    [tuple[MatchRecord, ...], FixtureContext],
    Mapping[str, Any],
]


def _validate_records(records: Sequence[MatchRecord], *, name: str) -> None:
    seen: set[str] = set()
    for record in records:
        if not isinstance(record, MatchRecord):
            raise TypeError(f"{name} must contain only MatchRecord instances")
        if record.match_id in seen:
            raise ValueError(f"{name} contains duplicate match_id {record.match_id!r}")
        seen.add(record.match_id)
        if record.kickoff_utc.tzinfo is None or record.kickoff_utc.utcoffset() is None:
            raise ValueError(f"{name} contains a timezone-naive kickoff")
        if record.retrieved_at_utc.tzinfo is None or record.retrieved_at_utc.utcoffset() is None:
            raise ValueError(f"{name} contains a timezone-naive retrieval timestamp")


def generate_walk_forward_forecasts(
    history: Sequence[MatchRecord],
    fixtures: Sequence[MatchRecord],
    *,
    predictor: Predictor,
    minimum_training_rows: int = 1,
) -> list[WalkForwardForecast]:
    """Generate pre-kickoff predictions in chronological order.

    For a fixture at time T, training contains only records with kickoff < T
    and whose recorded retrieval/availability timestamp is also < T.
    Records not demonstrably available before T are excluded, even when their
    kickoff was earlier. Equal-time fixtures are excluded from one another, preventing order-dependent
    leakage when a batch of matches starts simultaneously.

    The callback cannot inspect the target fixture's goals because it receives a
    FixtureContext rather than the MatchRecord. Actual scores are attached only
    after the callback returns.
    """
    _validate_records(history, name="history")
    _validate_records(fixtures, name="fixtures")
    if isinstance(minimum_training_rows, bool) or not isinstance(minimum_training_rows, int) or minimum_training_rows < 1:
        raise ValueError("minimum_training_rows must be a positive integer")
    if not callable(predictor):
        raise TypeError("predictor must be callable")

    history_ids = {row.match_id for row in history}
    fixture_ids = {row.match_id for row in fixtures}
    overlap = history_ids & fixture_ids
    if overlap:
        raise ValueError(f"history and fixtures overlap on match IDs: {sorted(overlap)!r}")
    ordered_history = sorted(history, key=lambda row: (row.kickoff_utc, row.match_id))
    ordered_fixtures = sorted(fixtures, key=lambda row: (row.kickoff_utc, row.match_id))
    # Expanding-window evaluation: prior evaluated fixtures become eligible
    # training observations only after their result availability timestamp.
    all_candidates = tuple(ordered_history) + tuple(ordered_fixtures)
    results: list[WalkForwardForecast] = []

    for fixture in ordered_fixtures:
        cutoff = fixture.kickoff_utc.astimezone(timezone.utc)
        prior = tuple(
            row for row in all_candidates
            if row.kickoff_utc.astimezone(timezone.utc) < cutoff
            and row.retrieved_at_utc.astimezone(timezone.utc) < cutoff
        )
        if len(prior) < minimum_training_rows:
            raise ValueError(
                f"fixture {fixture.match_id!r} has {len(prior)} prior rows; "
                f"{minimum_training_rows} required"
            )

        context = FixtureContext(
            match_id=fixture.match_id,
            kickoff_utc=cutoff,
            competition=fixture.competition,
            home_team=fixture.home_team,
            away_team=fixture.away_team,
        )
        forecast = predictor(prior, context)
        if not isinstance(forecast, Mapping) or not forecast:
            raise ValueError(f"predictor returned no probability mapping for {fixture.match_id!r}")
        results.append(
            WalkForwardForecast(
                match_id=fixture.match_id,
                kickoff_utc=cutoff,
                training_rows=len(prior),
                actual_home_goals=fixture.home_goals,
                actual_away_goals=fixture.away_goals,
                probabilities=dict(forecast),
            )
        )
    return results

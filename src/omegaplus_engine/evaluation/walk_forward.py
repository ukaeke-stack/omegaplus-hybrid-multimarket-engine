"""Leakage-safe rolling-origin forecast generation with evidenced result cutoffs."""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from omegaplus_engine.data.availability import (
    ResultAvailability, validate_availability_ledger, version_visible_at,
)
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.schema_v2 import (
    CanonicalResultVersion, validate_result_versions,
)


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


Predictor = Callable[[tuple[MatchRecord, ...], FixtureContext], Mapping[str, Any]]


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
    availability_ledger: Sequence[ResultAvailability] | None = None,
    require_result_availability: bool = False,
    result_versions: Sequence[CanonicalResultVersion] | None = None,
) -> list[WalkForwardForecast]:
    """Generate forecasts using only results knowable at each fixture cutoff.

    Strict mode requires source-backed availability evidence. Bulk-import
    retrieval timestamps are not a substitute for public result availability.
    A result is eligible only when kickoff < cutoff and an evidenced version
    was available at or before cutoff. Multiple versions require matching score
    snapshots, so later corrections cannot rewrite earlier feature history.

    The non-strict path retains the legacy retrieval-time filter for backwards
    compatibility and must not be used to claim strict historical validity.
    """
    _validate_records(history, name="history")
    _validate_records(fixtures, name="fixtures")
    if isinstance(minimum_training_rows, bool) or not isinstance(minimum_training_rows, int) or minimum_training_rows < 1:
        raise ValueError("minimum_training_rows must be a positive integer")
    if not callable(predictor):
        raise TypeError("predictor must be callable")
    if require_result_availability and availability_ledger is None:
        raise ValueError("strict result-availability mode requires availability_ledger")

    ledger_by_match: dict[str, list[ResultAvailability]] = {}
    score_versions = validate_result_versions(result_versions or ())
    if availability_ledger is not None:
        for row in validate_availability_ledger(availability_ledger):
            ledger_by_match.setdefault(row.match_id, []).append(row)
        ledger_keys = {
            (row.match_id, row.version_id)
            for rows in ledger_by_match.values() for row in rows
        }
        orphaned = set(score_versions) - ledger_keys
        if orphaned:
            raise ValueError(
                f"score snapshots have no matching availability entries: {sorted(orphaned)}"
            )

    history_ids = {row.match_id for row in history}
    fixture_ids = {row.match_id for row in fixtures}
    overlap = history_ids & fixture_ids
    if overlap:
        raise ValueError(f"history and fixtures overlap on match IDs: {sorted(overlap)!r}")

    ordered_history = sorted(history, key=lambda row: (row.kickoff_utc, row.match_id))
    ordered_fixtures = sorted(fixtures, key=lambda row: (row.kickoff_utc, row.match_id))
    candidates = tuple(ordered_history) + tuple(ordered_fixtures)
    results: list[WalkForwardForecast] = []

    for fixture in ordered_fixtures:
        cutoff = fixture.kickoff_utc.astimezone(timezone.utc)
        prior_rows: list[MatchRecord] = []
        for row in candidates:
            if row.kickoff_utc.astimezone(timezone.utc) >= cutoff:
                continue
            if availability_ledger is None:
                if row.retrieved_at_utc.astimezone(timezone.utc) < cutoff:
                    prior_rows.append(row)
                continue

            visible = version_visible_at(
                ledger_by_match.get(row.match_id, ()),
                match_id=row.match_id,
                cutoff_utc=cutoff,
            )
            if visible is None:
                continue
            snapshot = score_versions.get((row.match_id, visible.version_id))
            versions = ledger_by_match.get(row.match_id, ())
            if snapshot is None and (
                require_result_availability or len(versions) > 1
            ):
                raise ValueError(
                    f"missing score snapshot (exact version binding required) for visible result version "
                    f"{row.match_id!r}/{visible.version_id!r}"
                )
            prior_rows.append(MatchRecord(
                match_id=row.match_id,
                kickoff_utc=row.kickoff_utc,
                competition=row.competition,
                home_team=row.home_team,
                away_team=row.away_team,
                home_goals=snapshot.home_goals if snapshot else row.home_goals,
                away_goals=snapshot.away_goals if snapshot else row.away_goals,
                source=row.source,
                retrieved_at_utc=row.retrieved_at_utc,
            ))

        prior = tuple(prior_rows)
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
        results.append(WalkForwardForecast(
            match_id=fixture.match_id,
            kickoff_utc=cutoff,
            training_rows=len(prior),
            actual_home_goals=fixture.home_goals,
            actual_away_goals=fixture.away_goals,
            probabilities=dict(forecast),
        ))
    return results

"""Deterministic, operator-invoked planning for prospective Over 2.5 forecasts.

This module plans work from already-ingested canonical fixtures. It does not
schedule background jobs, fetch provider data, or issue forecasts.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Mapping, Sequence

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.source_registry import DataSource, require_source_permission


TERMINAL_OR_UNAVAILABLE = {
    "live", "in_progress", "completed", "finished", "postponed",
    "cancelled", "canceled", "abandoned", "suspended",
}
ELIGIBLE_STATUSES = {"scheduled", "not_started", "not_started_yet"}


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class FixtureRunDecision:
    fixture_id: str
    competition_id: str
    source_id: str
    kickoff_utc: datetime | None
    status: str
    reason: str


@dataclass(frozen=True, slots=True)
class FixtureRunPlan:
    planned_at_utc: datetime
    lookahead: timedelta
    decisions: tuple[FixtureRunDecision, ...]

    @property
    def eligible_fixture_ids(self) -> tuple[str, ...]:
        return tuple(item.fixture_id for item in self.decisions if item.status == "eligible")

    @property
    def counts(self) -> dict[str, int]:
        result: dict[str, int] = {}
        for item in self.decisions:
            result[item.status] = result.get(item.status, 0) + 1
        return dict(sorted(result.items()))


def plan_fixture_runs(
    fixtures: Sequence[CanonicalMatchV2],
    *,
    fixture_statuses: Mapping[str, str],
    sources: Mapping[str, DataSource],
    now_utc: datetime,
    lookahead: timedelta,
    max_feed_age: timedelta,
    minimum_lead: timedelta = timedelta(minutes=5),
) -> FixtureRunPlan:
    """Return a stable plan; caller must explicitly execute any eligible work.

    Every input row is represented. Duplicate IDs are marked conflict rather
    than silently choosing one. Unknown/missing provider statuses fail closed.
    """
    now = _aware_utc(now_utc, "now_utc")
    if not isinstance(lookahead, timedelta) or lookahead <= timedelta(0):
        raise ValueError("lookahead must be a positive timedelta")
    if not isinstance(max_feed_age, timedelta) or max_feed_age <= timedelta(0):
        raise ValueError("max_feed_age must be a positive timedelta")
    if not isinstance(minimum_lead, timedelta) or minimum_lead < timedelta(0):
        raise ValueError("minimum_lead must be a non-negative timedelta")

    counts: dict[str, int] = {}
    for fixture in fixtures:
        counts[fixture.match_id] = counts.get(fixture.match_id, 0) + 1

    decisions: list[FixtureRunDecision] = []
    for fixture in sorted(fixtures, key=lambda row: (row.match_id, row.source)):
        kickoff = (
            _aware_utc(fixture.kickoff_utc, "kickoff_utc")
            if fixture.kickoff_utc is not None else None
        )
        retrieved = _aware_utc(fixture.retrieved_at_utc, "retrieved_at_utc")
        raw_status = fixture_statuses.get(fixture.match_id)
        normalized_status = raw_status.strip().casefold() if isinstance(raw_status, str) else ""
        status, reason = "eligible", "fixture passes planning gates"

        if counts[fixture.match_id] > 1:
            status, reason = "conflict", "duplicate fixture identity in input"
        elif fixture.date_precision != "timestamp" or kickoff is None:
            status, reason = "skipped_missing_kickoff", "timestamp-precision kickoff is required"
        elif retrieved > now:
            status, reason = "skipped_invalid_feed_time", "feed retrieval timestamp is in the future"
        elif now - retrieved > max_feed_age:
            status, reason = "skipped_stale", "fixture feed exceeds configured maximum age"
        elif normalized_status in TERMINAL_OR_UNAVAILABLE:
            status, reason = "skipped_unavailable", f"provider status is {normalized_status}"
        elif normalized_status not in ELIGIBLE_STATUSES:
            status, reason = "skipped_unknown_status", "provider status is missing or unrecognized"
        elif kickoff <= now:
            status, reason = "skipped_started", "kickoff is not in the future"
        elif kickoff < now + minimum_lead:
            status, reason = "skipped_insufficient_lead", "fixture is inside the minimum forecast lead time"
        elif kickoff > now + lookahead:
            status, reason = "skipped_outside_lookahead", "fixture is beyond configured lookahead"
        else:
            source = sources.get(fixture.source)
            if source is None:
                status, reason = "skipped_unregistered_source", "fixture source is not registered"
            else:
                try:
                    require_source_permission(source, "acquisition")
                except PermissionError:
                    status, reason = "skipped_source_permission", "source acquisition is not enabled"

        decisions.append(FixtureRunDecision(
            fixture_id=fixture.match_id,
            competition_id=fixture.competition_id,
            source_id=fixture.source,
            kickoff_utc=kickoff,
            status=status,
            reason=reason,
        ))

    return FixtureRunPlan(
        planned_at_utc=now,
        lookahead=lookahead,
        decisions=tuple(decisions),
    )

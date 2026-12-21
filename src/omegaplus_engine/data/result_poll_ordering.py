"""Fail-closed ordering for prospective result observations.

UTC timestamps are retained as display/evidence values, never used to order
observations across polls when the wall clock may have moved backwards.
A clock domain identifies one monotonic-clock epoch (normally host boot ID
plus clock implementation); process IDs must not be included because a
process restart does not reset the host monotonic clock.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True, slots=True)
class TimedResultObservation:
    result_state: str
    response_received_at_utc: str | None
    clock_domain_id: str | None
    monotonic_received: float | None


@dataclass(frozen=True, slots=True)
class OrderedAvailability:
    status: str
    last_not_settled_at_utc: str | None = None
    first_completed_at_utc: str | None = None
    interval_seconds: float | None = None
    reason: str | None = None


def derive_ordered_availability(
    observations: tuple[TimedResultObservation, ...] | list[TimedResultObservation],
) -> OrderedAvailability:
    """Derive an availability bracket only when a shared monotonic domain proves order.

    Failed attempts, unknown states, and observations without a response
    timestamp are not result-state transitions. A mixture of clock domains,
    missing monotonic samples, invalid samples, or duplicate samples fails
    closed instead of sorting by UTC wall time.
    """
    eligible = [
        item for item in observations
        if item.result_state in {"not_settled", "completed", "corrected", "postponed", "abandoned"}
        and item.response_received_at_utc is not None
    ]
    if not eligible:
        return OrderedAvailability(status="insufficient_evidence", reason="no_result_state_observations")

    domains = {item.clock_domain_id for item in eligible}
    if None in domains or len(domains) != 1:
        return OrderedAvailability(status="ambiguous", reason="observations_span_clock_domains")

    samples = [item.monotonic_received for item in eligible]
    if any(
        isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value)
        for value in samples
    ):
        return OrderedAvailability(status="ambiguous", reason="missing_or_invalid_monotonic_sample")

    if len(set(samples)) != len(samples):
        return OrderedAvailability(status="ambiguous", reason="non_unique_monotonic_samples")

    ordered = sorted(eligible, key=lambda item: item.monotonic_received)
    last_unsettled = None
    first_completed = None
    for item in ordered:
        if item.result_state == "not_settled" and first_completed is None:
            last_unsettled = item.response_received_at_utc
        elif item.result_state == "completed" and first_completed is None:
            first_completed = item.response_received_at_utc

    if first_completed is None:
        return OrderedAvailability(
            status="incomplete",
            last_not_settled_at_utc=last_unsettled,
            reason="no_completed_observation",
        )
    if last_unsettled is None:
        return OrderedAvailability(
            status="incomplete",
            first_completed_at_utc=first_completed,
            reason="no_preceding_not_settled_observation",
        )

    before = datetime.fromisoformat(last_unsettled)
    after = datetime.fromisoformat(first_completed)
    seconds = (after - before).total_seconds()
    if seconds < 0:
        # UTC rollback is allowed; the monotonic domain proves event order,
        # but wall-clock elapsed duration is not trustworthy.
        seconds = None
    return OrderedAvailability(
        status="bracketed",
        last_not_settled_at_utc=last_unsettled,
        first_completed_at_utc=first_completed,
        interval_seconds=seconds,
    )

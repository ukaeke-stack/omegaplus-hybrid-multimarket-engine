"""Decision reporting for prospective result-observation cutoff evidence.

This module evaluates only the observed-result timing sub-gate. A passing
decision is not a training-eligible label: fixture identity, score validation,
kickoff chronology, feature snapshot availability, licence and dataset
completeness remain independent requirements.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Literal

from omegaplus_engine.data.result_poll_ledger import ResultAvailabilityInterval

CollectionKind = Literal["prospective", "historical_backfill"]
ReasonCode = Literal[
    "observed_completed_by_cutoff",
    "completion_after_cutoff",
    "completion_not_observed",
    "missing_completion_upper_bound",
    "invalid_completion_upper_bound",
    "historical_backfill_excluded",
]


@dataclass(frozen=True, slots=True)
class ObservedResultCutoffDecision:
    """Outcome of the observed-completion timing sub-gate, not model eligibility."""

    gate_passed: bool
    reason_code: ReasonCode
    cutoff_utc: datetime
    observed_completion_upper_bound_utc: datetime | None


def evaluate_observed_result_cutoff(
    interval: ResultAvailabilityInterval,
    *,
    cutoff_utc: datetime,
    collection_kind: CollectionKind,
) -> ObservedResultCutoffDecision:
    """Evaluate whether prospective completion was observed by a cutoff.

    Historical backfills are always excluded. The first observed completed
    response is treated only as an upper bound on collector knowledge, never
    as an exact provider publication timestamp.
    """
    if not isinstance(interval, ResultAvailabilityInterval):
        raise TypeError("interval must be a ResultAvailabilityInterval")
    if not isinstance(cutoff_utc, datetime):
        raise TypeError("cutoff_utc must be a datetime")
    if cutoff_utc.tzinfo is None or cutoff_utc.utcoffset() is None:
        raise ValueError("cutoff_utc must be timezone-aware")
    if collection_kind not in {"prospective", "historical_backfill"}:
        raise ValueError("collection_kind must be prospective or historical_backfill")

    cutoff = cutoff_utc.astimezone(timezone.utc)
    if collection_kind == "historical_backfill":
        return ObservedResultCutoffDecision(
            False, "historical_backfill_excluded", cutoff, None
        )
    if not interval.first_completed_at_utc:
        return ObservedResultCutoffDecision(
            False, "completion_not_observed", cutoff, None
        )
    if not interval.first_completed_is_upper_bound:
        return ObservedResultCutoffDecision(
            False, "missing_completion_upper_bound", cutoff, None
        )
    try:
        observed = datetime.fromisoformat(
            interval.first_completed_at_utc.replace("Z", "+00:00")
        )
    except (AttributeError, TypeError, ValueError):
        return ObservedResultCutoffDecision(
            False, "invalid_completion_upper_bound", cutoff, None
        )
    if observed.tzinfo is None or observed.utcoffset() is None:
        return ObservedResultCutoffDecision(
            False, "invalid_completion_upper_bound", cutoff, None
        )
    observed = observed.astimezone(timezone.utc)
    passed = observed <= cutoff
    return ObservedResultCutoffDecision(
        passed,
        "observed_completed_by_cutoff" if passed else "completion_after_cutoff",
        cutoff,
        observed,
    )

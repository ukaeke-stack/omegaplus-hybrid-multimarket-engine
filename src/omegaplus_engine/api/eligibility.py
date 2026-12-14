"""Pre-forecast eligibility gate for research-only forecast requests.

This module validates request timing and delegates fixture/market readiness to
the canonical fixture and market availability contracts. It does not generate
predictions, authorize serving, or call a provider.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable

from omegaplus_engine.api.fixtures import (
    FixtureSnapshot,
    market_availability_response,
)


@dataclass(frozen=True, slots=True)
class ForecastRequestEligibility:
    eligible: bool
    match_id: str
    market_id: str
    reason_code: str
    evaluated_at_utc: datetime


def _require_aware(value: datetime, field: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


def evaluate_forecast_request(
    *,
    fixture: FixtureSnapshot,
    market_id: str,
    supported_market_ids: Iterable[str],
    research_opt_in: bool,
    requested_at_utc: datetime,
    forecast_cutoff_utc: datetime,
) -> ForecastRequestEligibility:
    """Return an explicit eligibility decision before any forecast is run.

    A request is eligible only for a verified, fresh, scheduled fixture; a
    catalogued non-planned market with an explicitly registered specialist;
    explicit research opt-in; and a forecast cutoff before kickoff and no
    later than the request timestamp.
    """
    _require_aware(requested_at_utc, "requested_at_utc")
    _require_aware(forecast_cutoff_utc, "forecast_cutoff_utc")

    requested_at = requested_at_utc.astimezone(fixture.kickoff_utc.tzinfo)
    cutoff = forecast_cutoff_utc.astimezone(fixture.kickoff_utc.tzinfo)
    if cutoff > requested_at:
        reason = "FORECAST_CUTOFF_AFTER_REQUEST"
    elif cutoff >= fixture.kickoff_utc:
        reason = "FORECAST_CUTOFF_NOT_PREMATCH"
    else:
        availability = market_availability_response(
            [market_id],
            fixture=fixture,
            supported_market_ids=supported_market_ids,
            research_opt_in=research_opt_in,
        )["data"][0]
        reason = (
            "ELIGIBLE_RESEARCH_REQUEST"
            if availability["availability"] == "available"
            else availability["reason"]
        )

    return ForecastRequestEligibility(
        eligible=reason == "ELIGIBLE_RESEARCH_REQUEST",
        match_id=fixture.match_id,
        market_id=market_id,
        reason_code=reason,
        evaluated_at_utc=requested_at_utc.astimezone(timezone.utc),
    )

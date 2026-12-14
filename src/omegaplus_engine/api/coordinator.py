"""Deterministic research-only multi-market forecast execution coordinator.

Fixture eligibility is request-wide. Market availability and forecast outcomes are
independent per market. The request becomes terminal only after every requested
market has an outcome; unexpected specialist failures fail the request.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from omegaplus_engine.api.fixtures import FixtureSnapshot, market_availability_response
from omegaplus_engine.api.requests import ForecastRequest, ForecastRequestRegistry
from omegaplus_engine.api.responses import abstention_response, forecast_response
from omegaplus_engine.markets.contracts import PredictionRequest
from omegaplus_engine.markets.router import MarketModelRouter

_FIXTURE_BLOCKS = {"STALE_FIXTURE_DATA", "FIXTURE_NOT_VERIFIED", "FIXTURE_NOT_PREMATCH"}


class ForecastExecutionCoordinator:
    """Execute queued research requests with isolated per-market outcomes."""

    def __init__(
        self, *, registry: ForecastRequestRegistry, router: MarketModelRouter,
        fixture_provider: Callable[[str], FixtureSnapshot], research_opt_in: bool,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if not isinstance(research_opt_in, bool):
            raise ValueError("research_opt_in must be an explicit boolean")
        self._registry = registry
        self._router = router
        self._fixture_provider = fixture_provider
        self._research_opt_in = research_opt_in
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def _now(self) -> datetime:
        value = self._clock()
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("coordinator clock must return an aware datetime")
        return value.astimezone(timezone.utc)

    def _availability(self, request: ForecastRequest, fixture: FixtureSnapshot):
        return market_availability_response(
            request.market_ids, fixture=fixture,
            supported_market_ids=self._router.supported_market_ids,
            research_opt_in=self._research_opt_in,
        )["data"]

    def _request_abstention(self, request: ForecastRequest, reason: str, message: str) -> dict:
        terminal = self._registry.transition(
            request.request_id, "abstained", occurred_at_utc=self._now(),
            reason_code=reason, reason_message=message,
        )
        return {
            "request": terminal.to_dict(), "outcome": "abstained", "forecasts": [],
            "abstentions": [
                abstention_response(match_id=request.match_id, market_id=market_id,
                                    code=reason, message=message)
                for market_id in request.market_ids
            ],
        }

    def execute(self, request_id: str) -> dict:
        """Run a queued request; refresh request-wide fixture gates before execution."""
        request = self._registry.get(request_id)
        if request.status != "queued":
            raise ValueError("only queued forecast requests can be executed")

        first_fixture = self._fixture_provider(request.match_id)
        first_availability = self._availability(request, first_fixture)
        fixture_block = next(
            (item for item in first_availability if item["reason"] in _FIXTURE_BLOCKS), None
        )
        if fixture_block is not None:
            return self._request_abstention(
                request, fixture_block["reason"],
                "Forecast withheld because the fixture is stale, unverified, or not pre-match.",
            )
        if first_fixture.match_id != request.match_id:
            return self._request_abstention(
                request, "FIXTURE_ID_MISMATCH",
                "The supplied fixture does not match the accepted request.",
            )

        # Refresh immediately before the queued -> running transition.
        current_fixture = self._fixture_provider(request.match_id)
        current_availability = self._availability(request, current_fixture)
        fixture_block = next(
            (item for item in current_availability if item["reason"] in _FIXTURE_BLOCKS), None
        )
        if fixture_block is not None:
            return self._request_abstention(
                request, fixture_block["reason"],
                "Fixture eligibility changed before specialist execution.",
            )
        if current_fixture.match_id != request.match_id:
            return self._request_abstention(
                request, "FIXTURE_ID_MISMATCH",
                "The refreshed fixture does not match the accepted request.",
            )

        self._registry.transition(
            request.request_id, "running", occurred_at_utc=self._now(),
            fixture_eligible=True,
        )
        forecasts, abstentions = [], []
        try:
            # Unsupported/planned markets abstain independently; no cross-market fallback.
            for item in current_availability:
                market_id = item["market_id"]
                if item["availability"] != "available":
                    abstentions.append(abstention_response(
                        match_id=request.match_id, market_id=market_id,
                        code=item["reason"],
                        message="This market is not eligible for research execution.",
                    ))
                    continue
                prediction_request = PredictionRequest(
                    match_id=request.match_id, market_id=market_id,
                    kickoff_utc=current_fixture.kickoff_utc,
                )
                prediction = self._router.predict(prediction_request)
                forecasts.append(forecast_response(prediction))
        except Exception as exc:
            self._registry.transition(
                request.request_id, "failed", occurred_at_utc=self._now(),
                reason_code="SPECIALIST_EXECUTION_FAILED",
                reason_message=f"Specialist execution failed: {type(exc).__name__}",
            )
            raise

        # A single request-level terminal event is written only after all market outcomes.
        if forecasts:
            terminal = self._registry.transition(
                request.request_id, "completed", occurred_at_utc=self._now()
            )
            outcome = "partial" if abstentions else "completed"
        else:
            terminal = self._registry.transition(
                request.request_id, "abstained", occurred_at_utc=self._now(),
                reason_code="NO_ELIGIBLE_MARKETS",
                reason_message="No requested market was eligible for execution.",
            )
            outcome = "abstained"
        return {
            "request": terminal.to_dict(), "outcome": outcome,
            "forecasts": forecasts, "abstentions": abstentions,
        }

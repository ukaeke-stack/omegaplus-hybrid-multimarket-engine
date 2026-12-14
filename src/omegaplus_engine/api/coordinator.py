"""Deterministic research-only forecast execution coordinator.

The coordinator consumes caller-supplied fixture snapshots and specialist models.
It does not fetch fixtures, serve HTTP traffic, or authorize live recommendations.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Callable

from omegaplus_engine.api.fixtures import (
    FixtureSnapshot,
    market_availability_response,
)
from omegaplus_engine.api.requests import ForecastRequest, ForecastRequestRegistry
from omegaplus_engine.api.responses import abstention_response, forecast_response
from omegaplus_engine.markets.contracts import PredictionRequest
from omegaplus_engine.markets.router import MarketModelRouter


class ForecastExecutionCoordinator:
    """Execute accepted research requests through exact specialist routing."""

    def __init__(
        self,
        *,
        registry: ForecastRequestRegistry,
        router: MarketModelRouter,
        fixture_provider: Callable[[str], FixtureSnapshot],
        research_opt_in: bool,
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
            request.market_ids,
            fixture=fixture,
            supported_market_ids=self._router.supported_market_ids,
            research_opt_in=self._research_opt_in,
        )["data"]

    def _abstain(self, request: ForecastRequest, market_id: str, reason: str, message: str):
        now = self._now()
        self._registry.transition(
            request.request_id,
            "abstained",
            occurred_at_utc=now,
            reason_code=reason,
            reason_message=message,
        )
        return {
            "request": self._registry.get(request.request_id).to_dict(),
            "forecasts": [],
            "abstentions": [
                abstention_response(
                    match_id=request.match_id,
                    market_id=market_id,
                    code=reason,
                    message=message,
                )
            ],
        }

    def execute(self, request_id: str) -> dict:
        """Run a queued request; fixture state is refreshed before routing."""
        request = self._registry.get(request_id)
        if request.status != "queued":
            raise ValueError("only queued forecast requests can be executed")

        # First gate: avoid transitioning into execution when current data is blocked.
        first_fixture = self._fixture_provider(request.match_id)
        first_availability = self._availability(request, first_fixture)
        blocked = next((item for item in first_availability if item["availability"] != "available"), None)
        if blocked is not None:
            return self._abstain(
                request, blocked["market_id"], blocked["reason"],
                "Forecast withheld because the fixture or market is not eligible.",
            )

        # Second fetch is deliberately adjacent to the queued -> running transition.
        current_fixture = self._fixture_provider(request.match_id)
        current_availability = self._availability(request, current_fixture)
        blocked = next((item for item in current_availability if item["availability"] != "available"), None)
        if blocked is not None:
            return self._abstain(
                request, blocked["market_id"], blocked["reason"],
                "Fixture eligibility changed before specialist execution.",
            )
        if current_fixture.match_id != request.match_id:
            return self._abstain(
                request, request.market_ids[0], "FIXTURE_ID_MISMATCH",
                "The refreshed fixture does not match the accepted request.",
            )

        self._registry.transition(
            request.request_id,
            "running",
            occurred_at_utc=self._now(),
            fixture_eligible=True,
        )
        predictions = []
        try:
            for market_id in request.market_ids:
                prediction_request = PredictionRequest(
                    match_id=request.match_id,
                    market_id=market_id,
                    kickoff_utc=current_fixture.kickoff_utc,
                )
                predictions.append(self._router.predict(prediction_request))
            for prediction in predictions:
                # Response serialization re-validates the canonical market contract.
                forecast_response(prediction)
        except Exception as exc:
            self._registry.transition(
                request.request_id,
                "failed",
                occurred_at_utc=self._now(),
                reason_code="SPECIALIST_EXECUTION_FAILED",
                reason_message=f"Specialist execution failed: {type(exc).__name__}",
            )
            raise

        completed = self._registry.transition(
            request.request_id, "completed", occurred_at_utc=self._now()
        )
        return {
            "request": completed.to_dict(),
            "forecasts": [forecast_response(item) for item in predictions],
            "abstentions": [],
        }

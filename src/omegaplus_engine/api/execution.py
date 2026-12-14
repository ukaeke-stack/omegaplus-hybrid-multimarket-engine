"""Eligibility-gated adapter for research-only champion shadow forecasts.

The gate runs before the strategy runtime. Rejected requests return an explicit
abstention and never invoke the model runner. This is not an HTTP endpoint or
production-serving path.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable

from omegaplus_engine.api.audit import ForecastRequestAuditLedger
from omegaplus_engine.api.eligibility import evaluate_forecast_request
from omegaplus_engine.api.fixtures import FixtureSnapshot
from omegaplus_engine.strategy.champion import ChampionRegistry
from omegaplus_engine.strategy.runtime import run_champion_shadow_forecast
from omegaplus_engine.data.ingest import MatchRecord


def execute_eligible_shadow_forecast(
    registry: ChampionRegistry,
    fixture: FixtureSnapshot,
    history: Iterable[MatchRecord],
    *,
    supported_market_ids: Iterable[str],
    research_opt_in: bool,
    requested_at_utc: datetime,
    fit_cutoff_utc: datetime,
    expected_code_version: str,
    market_id: str,
    audit_ledger: ForecastRequestAuditLedger | None = None,
    request_id: str | None = None,
) -> dict:
    """Gate a request, persist its decision when configured, then run shadow inference."""
    if (audit_ledger is None) != (request_id is None):
        raise ValueError("audit_ledger and request_id must be supplied together")

    def record_audit(eligible: bool, reason_code: str, evaluated_at: datetime) -> dict | None:
        if audit_ledger is None:
            return None
        return audit_ledger.record_decision(
            request_id=request_id,
            match_id=fixture.match_id,
            market_id=market_id,
            eligible=eligible,
            reason_code=reason_code,
            evaluated_at_utc=evaluated_at,
        )

    if market_id != "over_2_5":
        audit_record = record_audit(False, "SHADOW_RUNTIME_MARKET_UNSUPPORTED", requested_at_utc)
        return {
            "status": "abstained",
            "match_id": fixture.match_id,
            "market_id": market_id,
            "abstention": {
                "code": "SHADOW_RUNTIME_MARKET_UNSUPPORTED",
                "message": "The current champion shadow runtime supports only over_2_5.",
            },
            "model_execution_started": False,
            "production_eligible": False,
            "deployment_authorized": False,
            "audit_record": audit_record,
        }

    decision = evaluate_forecast_request(
        fixture=fixture,
        market_id=market_id,
        supported_market_ids=supported_market_ids,
        research_opt_in=research_opt_in,
        requested_at_utc=requested_at_utc,
        forecast_cutoff_utc=fit_cutoff_utc,
    )
    audit_record = record_audit(decision.eligible, decision.reason_code, decision.evaluated_at_utc)
    if not decision.eligible:
        return {
            "status": "abstained",
            "match_id": fixture.match_id,
            "market_id": market_id,
            "abstention": {
                "code": decision.reason_code,
                "message": "Forecast execution was blocked by the research eligibility gate.",
            },
            "model_execution_started": False,
            "production_eligible": False,
            "deployment_authorized": False,
            "audit_record": audit_record,
        }

    result = run_champion_shadow_forecast(
        registry,
        market_id,
        history,
        fit_cutoff_utc=fit_cutoff_utc,
        forecast_at_utc=requested_at_utc,
        expected_code_version=expected_code_version,
        home_team=fixture.home_team_name,
        away_team=fixture.away_team_name,
        competition=fixture.competition_name,
    )
    return {
        **result,
        "match_id": fixture.match_id,
        "eligibility": {
            "status": "eligible_research_only",
            "reason_code": decision.reason_code,
            "evaluated_at_utc": decision.evaluated_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        },
        "model_execution_started": True,
        "production_eligible": False,
        "deployment_authorized": False,
        "audit_record": audit_record,
    }

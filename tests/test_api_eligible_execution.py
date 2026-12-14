from datetime import datetime, timezone

import pytest

import omegaplus_engine.api.execution as execution
from omegaplus_engine.api.fixtures import FixtureSnapshot

UTC = timezone.utc


def _fixture(**overrides):
    values = {
        "match_id": "match-123",
        "competition_id": "league-1",
        "competition_name": "Premier Division",
        "country": "Nigeria",
        "season": "2026/27",
        "kickoff_utc": datetime(2026, 12, 20, 15, tzinfo=UTC),
        "home_team_id": "team-home",
        "home_team_name": "Home FC",
        "away_team_id": "team-away",
        "away_team_name": "Away FC",
        "status": "scheduled",
        "verification": "verified",
        "retrieved_at_utc": datetime(2026, 12, 20, 10, tzinfo=UTC),
        "stale": False,
    }
    values.update(overrides)
    return FixtureSnapshot(**values)


def _args(**overrides):
    values = {
        "registry": object(),
        "fixture": _fixture(),
        "history": [],
        "supported_market_ids": ["over_2_5"],
        "research_opt_in": True,
        "requested_at_utc": datetime(2026, 12, 20, 12, tzinfo=UTC),
        "fit_cutoff_utc": datetime(2026, 12, 20, 11, 55, tzinfo=UTC),
        "expected_code_version": "test-version",
        "market_id": "over_2_5",
    }
    values.update(overrides)
    return values


def test_ineligible_request_abstains_without_invoking_model_runtime(monkeypatch):
    calls = []
    monkeypatch.setattr(
        execution,
        "run_champion_shadow_forecast",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )

    result = execution.execute_eligible_shadow_forecast(
        **_args(research_opt_in=False)
    )

    assert result["status"] == "abstained"
    assert result["abstention"]["code"] == "RESEARCH_OPT_IN_REQUIRED"
    assert result["model_execution_started"] is False
    assert result["production_eligible"] is False
    assert calls == []


def test_eligible_request_invokes_shadow_runtime_with_fixture_identity(monkeypatch):
    captured = {}

    def fake_runtime(registry, market_id, history, **kwargs):
        captured.update(
            registry=registry,
            market_id=market_id,
            history=history,
            **kwargs,
        )
        return {
            "status": "shadow_forecast_not_production",
            "production_eligible": False,
            "deployment_authorized": False,
        }

    monkeypatch.setattr(execution, "run_champion_shadow_forecast", fake_runtime)
    args = _args()
    result = execution.execute_eligible_shadow_forecast(**args)

    assert captured["market_id"] == "over_2_5"
    assert captured["home_team"] == "Home FC"
    assert captured["away_team"] == "Away FC"
    assert captured["competition"] == "Premier Division"
    assert captured["fit_cutoff_utc"] == args["fit_cutoff_utc"]
    assert captured["forecast_at_utc"] == args["requested_at_utc"]
    assert result["match_id"] == "match-123"
    assert result["eligibility"]["status"] == "eligible_research_only"
    assert result["model_execution_started"] is True
    assert result["production_eligible"] is False
    assert result["deployment_authorized"] is False


def test_market_without_current_shadow_runtime_support_abstains_before_gate_or_model(monkeypatch):
    calls = []
    monkeypatch.setattr(
        execution,
        "run_champion_shadow_forecast",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    result = execution.execute_eligible_shadow_forecast(
        **_args(market_id="both_teams_to_score", supported_market_ids=["both_teams_to_score"])
    )
    assert result["status"] == "abstained"
    assert result["abstention"]["code"] == "SHADOW_RUNTIME_MARKET_UNSUPPORTED"
    assert result["model_execution_started"] is False
    assert calls == []


def test_rejected_request_is_audited_and_never_invokes_runtime(monkeypatch):
    from omegaplus_engine.api.audit import ForecastRequestAuditLedger

    ledger = ForecastRequestAuditLedger()
    calls = []
    monkeypatch.setattr(
        execution,
        "run_champion_shadow_forecast",
        lambda *args, **kwargs: calls.append((args, kwargs)),
    )
    result = execution.execute_eligible_shadow_forecast(
        **_args(research_opt_in=False),
        audit_ledger=ledger,
        request_id="req-rejected",
    )
    assert result["status"] == "abstained"
    assert result["model_execution_started"] is False
    assert ledger.get("req-rejected")["eligible"] is False
    assert ledger.list_for_match("match-123")[0]["reason_code"] == "RESEARCH_OPT_IN_REQUIRED"
    assert calls == []


def test_eligible_decision_is_durably_audited_before_model_runtime(monkeypatch):
    from omegaplus_engine.api.audit import ForecastRequestAuditLedger

    ledger = ForecastRequestAuditLedger()
    observed = {}

    def fake_runtime(*args, **kwargs):
        observed["audit"] = ledger.get("req-eligible")
        return {
            "status": "shadow_forecast_not_production",
            "production_eligible": False,
            "deployment_authorized": False,
        }

    monkeypatch.setattr(execution, "run_champion_shadow_forecast", fake_runtime)
    result = execution.execute_eligible_shadow_forecast(
        **_args(),
        audit_ledger=ledger,
        request_id="req-eligible",
    )
    assert observed["audit"]["eligible"] is True
    assert observed["audit"]["reason_code"] == "ELIGIBLE_RESEARCH_REQUEST"
    assert result["audit_record"]["status"] == "audit_recorded"
    assert result["model_execution_started"] is True


def test_audit_configuration_requires_ledger_and_request_id_together():
    from omegaplus_engine.api.audit import ForecastRequestAuditLedger

    ledger = ForecastRequestAuditLedger()
    with pytest.raises(ValueError, match="supplied together"):
        execution.execute_eligible_shadow_forecast(
            **_args(),
            audit_ledger=ledger,
        )

from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.champion import AutoPromotionAuthorization, ChampionRegistry
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.runtime import run_champion_shadow_forecast

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def candidate(code_version="git:runtime-test"):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": 90, "prior_strength": 8},
        code_version=code_version,
        hypothesis="Run the registered champion in shadow mode.",
    )


def records():
    teams = (("A", "B"), ("B", "C"), ("C", "A"))
    scores = ((2, 1), (0, 0), (1, 2), (3, 1), (1, 1), (2, 2), (0, 1), (4, 0))
    result = []
    for day in range(1, 25):
        home, away = teams[(day - 1) % len(teams)]
        hg, ag = scores[(day - 1) % len(scores)]
        kickoff = BASE + timedelta(days=day)
        result.append(MatchRecord(
            str(day), kickoff, "League", home, away, hg, ag,
            "test-source", kickoff + timedelta(hours=2),
        ))
    return result


def register_champion():
    registry = ChampionRegistry()
    authorization = AutoPromotionAuthorization(
        authorization_id="runtime-auth",
        actor="accountable-operator",
        policy_version="shadow-runtime-v1",
        allowed_market_ids=("over_2_5",),
        max_promotions_per_30_days=2,
        minimum_hours_between_promotions=24,
        valid_from_utc=NOW - timedelta(days=1),
        expires_at_utc=NOW + timedelta(days=90),
        enabled=True,
    )
    registry.register_authorization(authorization, registered_at_utc=NOW)
    item = candidate()
    assessment = {
        "candidate_id": item.candidate_id,
        "eligible_for_human_promotion_review": True,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "assessment_fingerprint": "sha256:" + "a" * 64,
    }
    registry.promote(
        item, assessment, authorization_id=authorization.authorization_id,
        occurred_at_utc=NOW,
    )
    return registry, item


def test_registered_champion_runs_as_version_checked_shadow_forecast():
    registry, item = register_champion()
    result = run_champion_shadow_forecast(
        registry, "over_2_5", records(),
        fit_cutoff_utc=NOW - timedelta(days=1),
        forecast_at_utc=NOW + timedelta(days=1),
        expected_code_version="git:runtime-test",
        home_team="A", away_team="B", competition="League",
    )
    assert result["candidate_id"] == item.candidate_id
    assert result["artifact_fingerprint"] == item.artifact_fingerprint
    assert result["forecast"]["status"] == "research_forecast_not_validated"
    assert 0 <= result["forecast"]["prediction"]["over_2_5_probability"] <= 1
    assert result["status"] == "shadow_forecast_not_production"
    assert result["production_eligible"] is False
    assert result["deployment_authorized"] is False
    registry.close()


def test_shadow_runtime_rejects_missing_champion_and_wrong_code_version():
    registry = ChampionRegistry()
    with pytest.raises(LookupError, match="no registered champion"):
        run_champion_shadow_forecast(
            registry, "over_2_5", records(),
            fit_cutoff_utc=NOW - timedelta(days=1),
            forecast_at_utc=NOW + timedelta(days=1),
            expected_code_version="git:runtime-test",
            home_team="A", away_team="B", competition="League",
        )
    registry.close()

    registry, _ = register_champion()
    with pytest.raises(RuntimeError, match="code version"):
        run_champion_shadow_forecast(
            registry, "over_2_5", records(),
            fit_cutoff_utc=NOW - timedelta(days=1),
            forecast_at_utc=NOW + timedelta(days=1),
            expected_code_version="git:wrong-version",
            home_team="A", away_team="B", competition="League",
        )
    registry.close()


def test_shadow_runtime_rejects_cutoff_at_or_after_forecast_time():
    registry, _ = register_champion()
    with pytest.raises(ValueError, match="earlier than forecast_at_utc"):
        run_champion_shadow_forecast(
            registry, "over_2_5", records(),
            fit_cutoff_utc=NOW + timedelta(days=1),
            forecast_at_utc=NOW + timedelta(days=1),
            expected_code_version="git:runtime-test",
            home_team="A", away_team="B", competition="League",
        )
    registry.close()


def test_shadow_runtime_rejects_market_mismatch():
    registry, _ = register_champion()
    with pytest.raises(LookupError, match="no registered champion"):
        run_champion_shadow_forecast(
            registry, "btts", records(),
            fit_cutoff_utc=NOW - timedelta(days=1),
            forecast_at_utc=NOW + timedelta(days=1),
            expected_code_version="git:runtime-test",
            home_team="A", away_team="B", competition="League",
        )
    registry.close()



def test_shadow_runtime_rejects_forecasts_before_champion_activation():
    registry, _ = register_champion()
    with pytest.raises(ValueError, match="cannot precede champion activation"):
        run_champion_shadow_forecast(
            registry, "over_2_5", records(),
            fit_cutoff_utc=NOW - timedelta(days=2),
            forecast_at_utc=NOW - timedelta(hours=1),
            expected_code_version="git:runtime-test",
            home_team="A", away_team="B", competition="League",
        )
    registry.close()

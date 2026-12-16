from datetime import datetime, timedelta, timezone
import pytest
import hashlib
import json

from omegaplus_engine.strategy import champion as champion_module
from omegaplus_engine.strategy.champion import AutoPromotionAuthorization, ChampionRegistry
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.health import ChampionHealthMonitor, ChampionHealthPolicy
from omegaplus_engine.strategy.health_runtime import evaluate_active_champion_health_window
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
DATASET = "sha256:" + "e" * 64


def candidate(half_life):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:health-runtime-test",
        hypothesis=f"health runtime test {half_life}",
    )


def verified(item):
    payload = {
        "candidate_id": item.candidate_id,
        "candidate_artifact_fingerprint": item.artifact_fingerprint,
        "eligible_for_human_promotion_review": True,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "fixture_partition_verified": True,
        "fixture_partition_fingerprint": "sha256:" + "b" * 64,
        "experiment_id": "experiment_" + item.candidate_id[:12],
        "research_artifact_id": "evaluation_" + "c" * 24,
        "research_artifact_fingerprint": "sha256:" + "d" * 64,
        "policy_version": "health-runtime-v1",
        "reasons": [],
    }
    payload["assessment_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return payload


def promote(registry, item, monkeypatch, at):
    assessment = verified(item)
    monkeypatch.setattr(
        champion_module,
        "assess_registered_promotion_eligibility_with_partitions",
        lambda *args: assessment,
    )
    registry.promote_from_registered_evidence(
        item,
        experiment_registry=object(),
        experiment_id=assessment["experiment_id"],
        holdout=object(),
        shadow_ledger=object(),
        policy=object(),
        partitions=object(),
        authorization_id="health-runtime-auth",
        occurred_at_utc=at,
    )



def test_champion_health_rejects_ledger_configured_for_unverified_settlement():
    registry = ChampionRegistry()
    ledger = ShadowForecastLedger(allow_unverified_settlement=True)
    monitor = ChampionHealthMonitor()
    try:
        with pytest.raises(PermissionError, match="champion health evidence cannot use a ledger configured for unverified settlement"):
            evaluate_active_champion_health_window(
                registry, ledger, monitor, "over_2_5",
                window_end_utc=NOW + timedelta(days=1),
                recorded_at_utc=NOW + timedelta(days=1, hours=1),
                authorization_id="health-runtime-auth",
            )
    finally:
        ledger.close()
        monitor.close()
        registry.close()


def test_settled_ledger_drives_two_consecutive_health_windows_and_authorized_rollback(monkeypatch):
    registry = ChampionRegistry()
    auth = AutoPromotionAuthorization(
        authorization_id="health-runtime-auth",
        actor="accountable-operator",
        policy_version="health-runtime-v1",
        allowed_market_ids=("over_2_5",),
        max_promotions_per_30_days=3,
        minimum_hours_between_promotions=24,
        valid_from_utc=NOW - timedelta(days=1),
        expires_at_utc=NOW + timedelta(days=400),
        enabled=True,
        allow_automatic_rollback=True,
    )
    registry.register_authorization(auth, registered_at_utc=NOW)
    original = candidate(90)
    active = candidate(180)
    promote(registry, original, monkeypatch, NOW)
    activation = NOW + timedelta(days=2)
    promote(registry, active, monkeypatch, activation)

    ledger = ShadowForecastLedger()
    for index in range(200):
        kickoff = NOW + timedelta(days=index + 3)
        match_id = f"health-fixture-{index}"
        ledger.record_paired_forecast(
            active, original,
            match_id=match_id,
            competition="League",
            home_team=f"Home {index}",
            away_team=f"Away {index}",
            kickoff_utc=kickoff,
            forecast_at_utc=kickoff - timedelta(hours=1),
            candidate_frozen_at_utc=activation,
            research_dataset_fingerprint=DATASET,
            candidate_probability=0.95,
            benchmark_probability=0.20,
        )
        ledger._settle_fixture_impl(
            active.market_id, active.candidate_id, match_id,
            outcome=False,
            source_provenance="consensus:sha256:" + "f" * 64,
            settled_at_utc=kickoff + timedelta(hours=2),
            retrieved_at_utc=kickoff + timedelta(hours=2, minutes=5),
        )

    monitor = ChampionHealthMonitor()
    policy = ChampionHealthPolicy(
        minimum_settled_samples=100,
        consecutive_degraded_windows=2,
    )
    first_end = NOW + timedelta(days=103)
    first = evaluate_active_champion_health_window(
        registry, ledger, monitor, "over_2_5",
        window_end_utc=first_end,
        recorded_at_utc=first_end + timedelta(hours=1),
        authorization_id="health-runtime-auth",
        policy=policy,
        bootstrap_replicates=300,
        block_size=5,
    )
    assert first["status"] == "degradation_detected"
    assert first["health_window"]["sample_size"] == 100
    assert first["rollback_action"]["action"] == "none"

    second_end = NOW + timedelta(days=203)
    second = evaluate_active_champion_health_window(
        registry, ledger, monitor, "over_2_5",
        window_end_utc=second_end,
        recorded_at_utc=second_end + timedelta(hours=1),
        authorization_id="health-runtime-auth",
        policy=policy,
        bootstrap_replicates=300,
        block_size=5,
    )
    assert second["status"] == "rollback_triggered"
    assert second["rollback_action"]["action"] == "rollback"
    assert registry.get_champion("over_2_5")["candidate_id"] == original.candidate_id
    assert second["production_deployment_performed"] is False
    ledger.close()
    monitor.close()
    registry.close()

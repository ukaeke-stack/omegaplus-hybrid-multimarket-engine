from datetime import datetime, timedelta, timezone
import hashlib
import json
import sqlite3

import pytest

import omegaplus_engine.strategy.champion as champion_module
from omegaplus_engine.strategy.champion import AutoPromotionAuthorization, ChampionRegistry
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry
from omegaplus_engine.strategy.health import (
    ChampionHealthMonitor,
    ChampionHealthPolicy,
    ChampionHealthWindow,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)


def candidate(half_life):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:health-test",
        hypothesis=f"Health monitor test candidate {half_life}.",
    )


def auth(rollback=True):
    return AutoPromotionAuthorization(
        authorization_id="health-auth",
        actor="accountable-operator",
        policy_version="health-monitor-v1",
        allowed_market_ids=("over_2_5",),
        max_promotions_per_30_days=3,
        minimum_hours_between_promotions=24,
        valid_from_utc=NOW - timedelta(days=1),
        expires_at_utc=NOW + timedelta(days=90),
        enabled=True,
        allow_automatic_rollback=rollback,
    )


def assessment(item):
    payload = {
        "candidate_id": item.candidate_id,
        "market_id": item.market_id,
        "candidate_artifact_fingerprint": item.artifact_fingerprint,
        "eligible_for_human_promotion_review": True,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "fixture_partition_verified": True,
        "fixture_partition_fingerprint": "sha256:" + "b" * 64,
        "experiment_id": "health-experiment-" + item.candidate_id,
        "research_artifact_id": "evaluation_" + "c" * 24,
        "research_artifact_fingerprint": "sha256:" + "d" * 64,
        "policy_version": "health-monitor-v1",
        "reasons": [],
    }
    payload["assessment_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return payload


def promote_verified(registry, item, authorization, when, monkeypatch):
    verified = assessment(item)
    monkeypatch.setattr(
        champion_module,
        "assess_registered_promotion_eligibility_with_partitions",
        lambda *args: verified,
    )
    eligibility = MarketEligibilityRegistry()
    fingerprint = verified["assessment_fingerprint"]
    eligibility.set_state(item.market_id, "awaiting_human_approval", reason="ready",
        actor="research-operator", occurred_at_utc=when, evidence_fingerprint=fingerprint)
    eligibility.set_state(item.market_id, "approved", reason="reviewed",
        actor="named-reviewer", occurred_at_utc=when, evidence_fingerprint=fingerprint)
    try:
        return registry.promote_from_registered_evidence(
            item,
        experiment_registry=object(),
        experiment_id=verified["experiment_id"],
        holdout=object(),
        shadow_ledger=object(),
        policy=object(),
        partitions=object(),
        eligibility_registry=eligibility,
        authorization_id=authorization.authorization_id,
        occurred_at_utc=when,
        )
    finally:
        eligibility.close()


def registry_with_two_champions(monkeypatch, rollback=True):
    registry = ChampionRegistry()
    authorization = auth(rollback)
    registry.register_authorization(authorization, registered_at_utc=NOW)
    first, second = candidate(90), candidate(180)
    promote_verified(registry, first, authorization, NOW, monkeypatch)
    promoted_at = NOW + timedelta(days=2)
    promote_verified(registry, second, authorization, promoted_at, monkeypatch)
    return registry, first, second, authorization, promoted_at

def policy(**overrides):
    values = dict(
        minimum_settled_samples=100,
        consecutive_degraded_windows=2,
        maximum_brier_degradation=0.02,
        maximum_log_loss_degradation=0.02,
        maximum_expected_calibration_error=0.10,
        maximum_calibration_error=0.20,
    )
    values.update(overrides)
    return ChampionHealthPolicy(**values)


def window(item, benchmark, name, start, end, **overrides):
    values = dict(
        market_id="over_2_5",
        candidate_id=item.candidate_id,
        benchmark_candidate_id=benchmark.candidate_id,
        window_id=name,
        window_start_utc=start,
        window_end_utc=end,
        sample_size=150,
        brier_degradation_ci_lower=0.04,
        log_loss_degradation_ci_lower=0.03,
        expected_calibration_error=0.04,
        maximum_calibration_error=0.10,
        evidence_fingerprint="sha256:" + hashlib.sha256(name.encode()).hexdigest(),
    )
    values.update(overrides)
    return ChampionHealthWindow(**values)


def test_automatic_rollback_requires_consecutive_degraded_windows(monkeypatch):
    registry, previous, current, authorization, promoted_at = registry_with_two_champions(monkeypatch)
    monitor = ChampionHealthMonitor()
    first = window(current, previous, "window-1", promoted_at + timedelta(days=1),
                   promoted_at + timedelta(days=2))
    second = window(current, previous, "window-2", promoted_at + timedelta(days=2),
                    promoted_at + timedelta(days=3))
    first_result = monitor.evaluate_window(
        registry, first, authorization_id=authorization.authorization_id,
        recorded_at_utc=first.window_end_utc + timedelta(hours=1), policy=policy(),
    )
    assert first_result["decision_status"] == "degradation_detected"
    assert first_result["degradation_streak"] == 1
    assert registry.get_champion("over_2_5")["candidate_id"] == current.candidate_id

    second_result = monitor.evaluate_window(
        registry, second, authorization_id=authorization.authorization_id,
        recorded_at_utc=second.window_end_utc + timedelta(hours=1), policy=policy(),
    )
    assert second_result["decision_status"] == "rollback_triggered"
    assert second_result["action"]["action"] == "rollback"
    assert registry.get_champion("over_2_5")["candidate_id"] == previous.candidate_id
    assert [event["event_type"] for event in registry.list_events("over_2_5")] == [
        "promotion", "promotion", "rollback"
    ]
    # Replaying the same completed window is idempotent, even after the champion changed.
    replay = monitor.evaluate_window(
        registry, second, authorization_id=authorization.authorization_id,
        recorded_at_utc=second.window_end_utc + timedelta(hours=2), policy=policy(),
    )
    assert replay["decision_status"] == "rollback_triggered"
    assert registry.get_champion("over_2_5")["candidate_id"] == previous.candidate_id
    monitor.close()
    registry.close()


def test_single_bad_window_does_not_trigger_rollback_and_healthy_window_resets_streak(monkeypatch):
    registry, previous, current, authorization, promoted_at = registry_with_two_champions(monkeypatch)
    monitor = ChampionHealthMonitor()
    first = window(current, previous, "bad-1", promoted_at + timedelta(days=1),
                   promoted_at + timedelta(days=2))
    result = monitor.evaluate_window(
        registry, first, authorization_id=authorization.authorization_id,
        recorded_at_utc=first.window_end_utc + timedelta(hours=1), policy=policy(),
    )
    assert result["degradation_streak"] == 1

    healthy = window(
        current, previous, "healthy-1", first.window_end_utc,
        first.window_end_utc + timedelta(days=1),
        brier_degradation_ci_lower=0.0, log_loss_degradation_ci_lower=0.0,
    )
    healthy_result = monitor.evaluate_window(
        registry, healthy, authorization_id=authorization.authorization_id,
        recorded_at_utc=healthy.window_end_utc + timedelta(hours=1), policy=policy(),
    )
    assert healthy_result["decision_status"] == "healthy"
    assert healthy_result["degradation_streak"] == 0
    assert registry.get_champion("over_2_5")["candidate_id"] == current.candidate_id
    monitor.close()
    registry.close()


def test_insufficient_samples_do_not_count_as_degradation(monkeypatch):
    registry, previous, current, authorization, promoted_at = registry_with_two_champions(monkeypatch)
    monitor = ChampionHealthMonitor()
    item = window(current, previous, "small", promoted_at + timedelta(days=1),
                  promoted_at + timedelta(days=2), sample_size=20)
    result = monitor.evaluate_window(
        registry, item, authorization_id=authorization.authorization_id,
        recorded_at_utc=item.window_end_utc + timedelta(hours=1), policy=policy(),
    )
    assert result["decision_status"] == "insufficient_evidence"
    assert result["degradation_streak"] == 0
    monitor.close()
    registry.close()


def test_rollback_is_blocked_when_pre_authorization_disallows_it(monkeypatch):
    registry, previous, current, authorization, promoted_at = registry_with_two_champions(monkeypatch, rollback=False)
    monitor = ChampionHealthMonitor()
    first = window(current, previous, "blocked-1", promoted_at + timedelta(days=1),
                   promoted_at + timedelta(days=2))
    second = window(current, previous, "blocked-2", first.window_end_utc,
                    first.window_end_utc + timedelta(days=1))
    for item in (first, second):
        result = monitor.evaluate_window(
            registry, item, authorization_id=authorization.authorization_id,
            recorded_at_utc=item.window_end_utc + timedelta(hours=1), policy=policy(),
        )
    assert result["decision_status"] == "rollback_blocked"
    assert "not authorized" in result["action"]["reason"]
    assert registry.get_champion("over_2_5")["candidate_id"] == current.candidate_id
    monitor.close()
    registry.close()


def test_health_evidence_must_match_active_champion_and_previous_benchmark(monkeypatch):
    registry, previous, current, authorization, promoted_at = registry_with_two_champions(monkeypatch)
    monitor = ChampionHealthMonitor()
    invalid = window(previous, current, "wrong-candidate", promoted_at + timedelta(days=1),
                     promoted_at + timedelta(days=2))
    with pytest.raises(ValueError, match="not the active champion"):
        monitor.evaluate_window(
            registry, invalid, authorization_id=authorization.authorization_id,
            recorded_at_utc=invalid.window_end_utc + timedelta(hours=1), policy=policy(),
        )
    invalid = window(current, candidate(270), "wrong-benchmark", promoted_at + timedelta(days=1),
                     promoted_at + timedelta(days=2))
    with pytest.raises(ValueError, match="not the previous champion"):
        monitor.evaluate_window(
            registry, invalid, authorization_id=authorization.authorization_id,
            recorded_at_utc=invalid.window_end_utc + timedelta(hours=1), policy=policy(),
        )
    monitor.close()
    registry.close()


def test_health_windows_are_chronological_and_immutable(monkeypatch):
    registry, previous, current, authorization, promoted_at = registry_with_two_champions(monkeypatch)
    monitor = ChampionHealthMonitor()
    first = window(current, previous, "first", promoted_at + timedelta(days=1),
                   promoted_at + timedelta(days=2))
    monitor.evaluate_window(
        registry, first, authorization_id=authorization.authorization_id,
        recorded_at_utc=first.window_end_utc + timedelta(hours=1), policy=policy(),
    )
    overlap = window(current, previous, "overlap", first.window_start_utc,
                     first.window_end_utc + timedelta(days=1))
    with pytest.raises(ValueError, match="chronological and non-overlapping"):
        monitor.evaluate_window(
            registry, overlap, authorization_id=authorization.authorization_id,
            recorded_at_utc=overlap.window_end_utc + timedelta(hours=1), policy=policy(),
        )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        monitor._connection.execute("DELETE FROM champion_health_windows")
    monitor.close()
    registry.close()

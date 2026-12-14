from datetime import datetime, timedelta, timezone
import hashlib
import sqlite3

import pytest

from omegaplus_engine.strategy.champion import AutoPromotionAuthorization, ChampionRegistry
from omegaplus_engine.strategy.contracts import StrategyCandidate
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
    return {
        "candidate_id": item.candidate_id,
        "eligible_for_human_promotion_review": True,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "assessment_fingerprint": "sha256:" + "a" * 64,
    }


def registry_with_two_champions(rollback=True):
    registry = ChampionRegistry()
    authorization = auth(rollback)
    registry.register_authorization(authorization, registered_at_utc=NOW)
    first, second = candidate(90), candidate(180)
    registry.promote(first, assessment(first), authorization_id=authorization.authorization_id, occurred_at_utc=NOW)
    promoted_at = NOW + timedelta(days=2)
    registry.promote(second, assessment(second), authorization_id=authorization.authorization_id, occurred_at_utc=promoted_at)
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


def test_automatic_rollback_requires_consecutive_degraded_windows():
    registry, previous, current, authorization, promoted_at = registry_with_two_champions()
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


def test_single_bad_window_does_not_trigger_rollback_and_healthy_window_resets_streak():
    registry, previous, current, authorization, promoted_at = registry_with_two_champions()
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


def test_insufficient_samples_do_not_count_as_degradation():
    registry, previous, current, authorization, promoted_at = registry_with_two_champions()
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


def test_rollback_is_blocked_when_pre_authorization_disallows_it():
    registry, previous, current, authorization, promoted_at = registry_with_two_champions(rollback=False)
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


def test_health_evidence_must_match_active_champion_and_previous_benchmark():
    registry, previous, current, authorization, promoted_at = registry_with_two_champions()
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


def test_health_windows_are_chronological_and_immutable():
    registry, previous, current, authorization, promoted_at = registry_with_two_champions()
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

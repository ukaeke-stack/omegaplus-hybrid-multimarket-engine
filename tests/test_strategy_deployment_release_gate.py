from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.deployment_release_gate import (
    GatePolicy,
    ReleaseEvidence,
    evaluate_release,
    should_rollback,
)


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
POLICY = GatePolicy(required_evidence=("chronological_holdout", "market_contract", "data_rights"))


def evidence(**overrides):
    values = {
        "artifact_digest": "sha256:abc123",
        "market_id": "over_2_5",
        "generated_at": NOW,
        "evidence": {
            "chronological_holdout": True,
            "market_contract": True,
            "data_rights": True,
        },
        "holdout_samples": 700,
        "brier_score": 0.18,
        "calibration_error": 0.03,
        "live_error_rate": 0.01,
    }
    values.update(overrides)
    return ReleaseEvidence(**values)


def test_release_eligible_only_when_all_evidence_and_metrics_pass():
    result = evaluate_release(POLICY, evidence(), now=NOW)
    assert result["decision"] == "eligible_for_separate_deployment_authorization"
    assert result["failures"] == []


@pytest.mark.parametrize(
    ("changes", "failure"),
    [
        ({"evidence": {"chronological_holdout": True}}, "evidence_missing_or_failed:market_contract"),
        ({"holdout_samples": 499}, "holdout_sample_floor_not_met"),
        ({"brier_score": 0.23}, "metric_threshold_exceeded:brier_score"),
        ({"calibration_error": 0.06}, "metric_threshold_exceeded:calibration_error"),
        ({"live_error_rate": 0.03}, "metric_threshold_exceeded:live_error_rate"),
        ({"generated_at": NOW - timedelta(seconds=901)}, "evidence_stale_or_future_dated"),
    ],
)
def test_release_fails_closed(changes, failure):
    result = evaluate_release(POLICY, evidence(**changes), now=NOW)
    assert result["decision"] == "blocked"
    assert failure in result["failures"]


def test_market_identity_and_artifact_digest_are_bound_to_decision():
    result = evaluate_release(POLICY, evidence(), now=NOW)
    assert result["market_id"] == "over_2_5"
    assert result["artifact_digest"] == "sha256:abc123"


def test_release_policy_rejects_invalid_thresholds():
    with pytest.raises(ValueError):
        GatePolicy(required_evidence=("holdout",), max_brier_score=1.1)


def test_naive_evidence_timestamp_is_rejected():
    with pytest.raises(ValueError):
        evidence(generated_at=datetime(2026, 12, 17, 12, 0))


def test_rollback_recommended_after_health_failures_or_error_spike():
    health = should_rollback(consecutive_health_failures=3, observed_error_rate=0.0)
    errors = should_rollback(consecutive_health_failures=0, observed_error_rate=0.05)
    assert health["decision"] == "rollback_recommended"
    assert errors["decision"] == "rollback_recommended"


def test_rollback_not_recommended_when_metrics_are_healthy():
    result = should_rollback(consecutive_health_failures=0, observed_error_rate=0.01)
    assert result == {"decision": "continue_monitoring", "reasons": []}

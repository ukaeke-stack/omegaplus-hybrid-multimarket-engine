from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.evidence_retry_alerts import (
    EvidenceRetryAlertThresholds,
    evaluate_evidence_retry_alerts,
)


NOW = datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc)


def item(**overrides):
    value = {
        "provider_id": "provider-a",
        "evidence_kind": "terms",
        "retry_state": "scheduled",
        "retry_eligible_at_utc": (NOW - timedelta(minutes=20)).isoformat(),
        "retry_reason_code": "temporary_unavailable",
        "lease_state": "released",
        "attempts_exhausted": False,
        "evidence_status": "fresh",
        "worker_error_count": 0,
    }
    value.update(overrides)
    return value


def test_alerts_are_deterministic_and_escalate_overdue_retry():
    snapshot = {"generated_at_utc": NOW.isoformat(), "items": [item()]}
    policy = EvidenceRetryAlertThresholds(
        overdue_warning_seconds=600, overdue_critical_seconds=900
    )
    first = evaluate_evidence_retry_alerts(snapshot, now_utc=NOW, thresholds=policy)
    second = evaluate_evidence_retry_alerts(snapshot, now_utc=NOW, thresholds=policy)
    assert first == second
    assert first["counts"] == {"critical": 1, "warning": 0, "total": 1}
    assert first["alerts"][0]["code"] == "retry_overdue"
    assert first["alerts"][0]["observed_seconds"] == 1200


def test_alerts_cover_expired_blocked_exhausted_and_evidence_review():
    snapshot = {"items": [item(
        retry_state="blocked", retry_reason_code="policy_rejected",
        lease_state="expired", attempts_exhausted=True,
        evidence_status="changed",
    )]}
    result = evaluate_evidence_retry_alerts(snapshot, now_utc=NOW)
    codes = {alert["code"] for alert in result["alerts"]}
    assert codes == {
        "lease_expired", "retry_blocked", "retry_attempts_exhausted",
        "evidence_requires_review",
    }
    assert result["counts"] == {"critical": 3, "warning": 1, "total": 4}


def test_repeated_worker_errors_have_configurable_severity():
    snapshot = {"items": [item(
        retry_state="completed", retry_eligible_at_utc=None,
        worker_error_count=4,
    )]}
    policy = EvidenceRetryAlertThresholds(
        repeated_worker_errors_warning=2, repeated_worker_errors_critical=5
    )
    result = evaluate_evidence_retry_alerts(snapshot, now_utc=NOW, thresholds=policy)
    assert result["alerts"] == ({
        "provider_id": "provider-a", "evidence_kind": "terms",
        "code": "repeated_worker_failures", "severity": "warning",
        "observed_count": 4,
    },)


def test_future_retry_is_not_overdue_and_fresh_queue_has_no_alerts():
    snapshot = {"items": [item(
        retry_eligible_at_utc=(NOW + timedelta(minutes=10)).isoformat(),
        worker_error_count=0,
    )]}
    result = evaluate_evidence_retry_alerts(snapshot, now_utc=NOW)
    assert result["alerts"] == ()
    assert result["counts"]["total"] == 0


def test_input_snapshot_is_not_mutated_and_unsafe_reason_is_redacted():
    snapshot = {"items": [item(
        retry_state="blocked",
        retry_reason_code="secret token in provider response",
    )]}
    before = deepcopy(snapshot)
    result = evaluate_evidence_retry_alerts(snapshot, now_utc=NOW)
    assert snapshot == before
    blocked = next(alert for alert in result["alerts"] if alert["code"] == "retry_blocked")
    assert blocked["reason_code"] == "unclassified"
    assert "secret token" not in str(result)


def test_invalid_thresholds_are_rejected():
    with pytest.raises(ValueError, match="positive integers"):
        EvidenceRetryAlertThresholds(overdue_warning_seconds=0)
    with pytest.raises(ValueError, match="critical overdue"):
        EvidenceRetryAlertThresholds(overdue_warning_seconds=100, overdue_critical_seconds=99)
    with pytest.raises(ValueError, match="critical worker-error"):
        EvidenceRetryAlertThresholds(
            repeated_worker_errors_warning=3, repeated_worker_errors_critical=2
        )


def test_naive_clock_and_malformed_snapshot_are_rejected():
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_evidence_retry_alerts({"items": []}, now_utc=datetime(2026, 12, 18))
    with pytest.raises(ValueError, match="items sequence"):
        evaluate_evidence_retry_alerts({}, now_utc=NOW)

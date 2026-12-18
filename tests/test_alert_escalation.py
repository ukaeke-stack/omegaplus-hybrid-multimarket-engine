from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.alert_escalation import (
    AlertEscalationPolicy,
    evaluate_alert_escalation,
)


NOW = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)


def active(*, age_hours=1, acknowledgement=None):
    return {
        "alert_key": "a" * 64, "provider_id": "provider-a",
        "evidence_kind": "terms", "code": "retry_overdue",
        "severity": "warning", "state": "active",
        "recorded_at_utc": (NOW - timedelta(hours=age_hours)).isoformat(),
        "acknowledgement": acknowledgement,
    }


def test_unacknowledged_alert_escalates_by_age_without_mutation():
    record = active(age_hours=5)
    before = dict(record)
    result = evaluate_alert_escalation(
        [record], now_utc=NOW,
        policy=AlertEscalationPolicy(acknowledgement_due_seconds=1800,
                                     unresolved_critical_seconds=14400),
    )
    signals = {item["code"]: item["severity"] for item in result["alerts"][0]["signals"]}
    assert signals == {"acknowledgement_overdue": "warning", "unresolved_incident": "critical"}
    assert record == before
    assert result["counts"] == {"critical": 1, "warning": 1, "total": 2}


def test_acknowledgement_expires_but_does_not_resolve_alert():
    ack = {"reviewer_id": "reviewer-1",
           "acknowledged_at_utc": (NOW - timedelta(hours=30)).isoformat()}
    result = evaluate_alert_escalation([active(age_hours=2, acknowledgement=ack)], now_utc=NOW)
    assert result["alerts"][0]["signals"] == ({
        "code": "acknowledgement_expired", "severity": "warning",
        "age_seconds": 108000,
    },)


def test_recent_acknowledgement_has_no_expiry_signal():
    ack = {"reviewer_id": "reviewer-1",
           "acknowledged_at_utc": (NOW - timedelta(minutes=5)).isoformat()}
    result = evaluate_alert_escalation([active(age_hours=1, acknowledgement=ack)], now_utc=NOW)
    assert result["alerts"][0]["signals"] == ()


def test_future_created_alert_does_not_gain_negative_age():
    result = evaluate_alert_escalation(
        [active(age_hours=0)], now_utc=NOW - timedelta(hours=1)
    )
    assert result["alerts"][0]["age_seconds"] == 0


def test_invalid_policy_and_malformed_alert_are_rejected():
    with pytest.raises(ValueError, match="positive integers"):
        AlertEscalationPolicy(acknowledgement_due_seconds=0)
    with pytest.raises(ValueError, match="critical unresolved"):
        AlertEscalationPolicy(acknowledgement_due_seconds=100, unresolved_critical_seconds=99)
    with pytest.raises(ValueError, match="active alert"):
        evaluate_alert_escalation([{"state": "resolved"}], now_utc=NOW)
    with pytest.raises(ValueError, match="timezone-aware"):
        evaluate_alert_escalation([active()], now_utc=datetime(2026, 12, 18))

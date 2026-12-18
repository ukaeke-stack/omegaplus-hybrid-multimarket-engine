from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.markets.evidence_retry_alert_ledger import EvidenceRetryAlertLedger


NOW = datetime(2026, 12, 18, 15, 0, tzinfo=timezone.utc)


def evaluation(*alerts):
    return {"alerts": list(alerts)}


def alert(**overrides):
    value = {
        "provider_id": "provider-a", "evidence_kind": "terms",
        "code": "retry_overdue", "severity": "warning",
        "observed_seconds": 1200,
    }
    value.update(overrides)
    return value


def test_first_evaluation_raises_and_repeated_evaluation_is_idempotent(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "alerts.sqlite")
    first = ledger.record_evaluation(evaluation(alert()), recorded_at_utc=NOW)
    second = ledger.record_evaluation(evaluation(alert()), recorded_at_utc=NOW + timedelta(minutes=1))
    assert len(first["raised"]) == 1
    assert second == {"raised": (), "updated": (), "resolved": ()}
    active = ledger.active_alerts()
    assert len(active) == 1
    assert active[0]["state"] == "active"


def test_severity_or_details_change_appends_update_not_duplicate(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "alerts.sqlite")
    ledger.record_evaluation(evaluation(alert()), recorded_at_utc=NOW)
    change = ledger.record_evaluation(
        evaluation(alert(severity="critical", observed_seconds=4000)),
        recorded_at_utc=NOW + timedelta(minutes=1),
    )
    assert len(change["updated"]) == 1
    history = ledger.event_history(change["updated"][0])
    assert [event["severity"] for event in history] == ["warning", "critical"]


def test_missing_alert_resolves_and_later_reappearance_raises_new_event(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "alerts.sqlite")
    raised = ledger.record_evaluation(evaluation(alert()), recorded_at_utc=NOW)
    key = raised["raised"][0]
    resolved = ledger.record_evaluation(evaluation(), recorded_at_utc=NOW + timedelta(minutes=1))
    assert resolved["resolved"] == (key,)
    assert ledger.active_alerts() == ()
    again = ledger.record_evaluation(evaluation(alert()), recorded_at_utc=NOW + timedelta(minutes=2))
    assert again["raised"] == (key,)
    assert [e["state"] for e in ledger.event_history(key)] == ["active", "resolved", "active"]


def test_human_acknowledgement_is_audit_only_and_requires_active_alert(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "alerts.sqlite")
    key = ledger.record_evaluation(evaluation(alert()), recorded_at_utc=NOW)["raised"][0]
    with pytest.raises(ValueError, match="human reviewer"):
        ledger.acknowledge(key, reviewer_id="automated-worker", reason="ack",
                           evidence_reference="ticket-1", acknowledged_at_utc=NOW)
    ledger.acknowledge(
        key, reviewer_id="reviewer-1", reason="Investigating the retry backlog.",
        evidence_reference="incident-42", acknowledged_at_utc=NOW,
    )
    active = ledger.active_alerts()[0]
    assert active["state"] == "active"
    assert active["acknowledgement"]["reviewer_id"] == "reviewer-1"
    ledger.record_evaluation(evaluation(), recorded_at_utc=NOW + timedelta(minutes=1))
    with pytest.raises(ValueError, match="only an active alert"):
        ledger.acknowledge(key, reviewer_id="reviewer-2", reason="late ack",
                           evidence_reference="incident-42",
                           acknowledged_at_utc=NOW + timedelta(minutes=2))


def test_unsafe_details_are_redacted_before_persistence(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "alerts.sqlite")
    result = ledger.record_evaluation(
        evaluation(alert(reason_code="secret response token")),
        recorded_at_utc=NOW,
    )
    active = ledger.active_alerts()[0]
    assert active["details"]["reason_code"] == "unclassified"
    assert "secret response token" not in str(active)
    assert len(result["raised"]) == 1


def test_duplicate_identity_and_naive_timestamp_are_rejected(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "alerts.sqlite")
    with pytest.raises(ValueError, match="duplicate alert"):
        ledger.record_evaluation(evaluation(alert(), alert()), recorded_at_utc=NOW)
    with pytest.raises(ValueError, match="timezone-aware"):
        ledger.record_evaluation(evaluation(alert()), recorded_at_utc=datetime(2026, 12, 18))


def test_acknowledgement_history_is_append_only(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "alerts.sqlite")
    key = ledger.record_evaluation(evaluation(alert()), recorded_at_utc=NOW)["raised"][0]
    ledger.acknowledge(key, reviewer_id="reviewer-1", reason="Checked.",
                       evidence_reference="ticket-2", acknowledged_at_utc=NOW)
    import sqlite3
    with sqlite3.connect(ledger.path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM evidence_retry_alert_acknowledgements")

from datetime import datetime, timedelta, timezone

from omegaplus_engine.markets.alert_escalation import AlertEscalationPolicy
from omegaplus_engine.markets.evidence_retry_alert_ledger import EvidenceRetryAlertLedger
from omegaplus_engine.markets.evidence_retry_alerts import EvidenceRetryAlertThresholds
from omegaplus_engine.markets.operational_incident_workflow import OperationalIncidentWorkflow


NOW = datetime(2026, 12, 18, 16, 0, tzinfo=timezone.utc)


def snapshot(*, due_minutes=40, generated_at=NOW):
    return {
        "generated_at_utc": generated_at.isoformat(),
        "items": [{
            "provider_id": "provider-a", "evidence_kind": "terms",
            "retry_state": "scheduled",
            "retry_eligible_at_utc": (NOW - timedelta(minutes=due_minutes)).isoformat(),
            "lease_state": "released", "attempts_exhausted": False,
            "evidence_status": "fresh", "worker_error_count": 0,
        }],
    }


def test_workflow_connects_detection_persistence_and_escalation(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "incidents.sqlite")
    workflow = OperationalIncidentWorkflow(ledger)
    result = workflow.evaluate(
        snapshot(), now_utc=NOW,
        alert_thresholds=EvidenceRetryAlertThresholds(
            overdue_warning_seconds=600, overdue_critical_seconds=900
        ),
        escalation_policy=AlertEscalationPolicy(
            acknowledgement_due_seconds=1800, unresolved_critical_seconds=14400
        ),
    )
    assert result["detection_counts"]["critical"] == 1
    assert len(result["lifecycle"]["raised"]) == 1
    assert result["active_incident_count"] == 1
    assert result["escalation"]["alerts"][0]["signals"] == ()


def test_stale_snapshot_cannot_resolve_a_newer_incident(tmp_path):
    import pytest
    ledger = EvidenceRetryAlertLedger(tmp_path / "incidents.sqlite")
    workflow = OperationalIncidentWorkflow(ledger)
    workflow.evaluate(snapshot(), now_utc=NOW)
    stale = {
        "generated_at_utc": (NOW - timedelta(minutes=1)).isoformat(),
        "items": [],
    }
    with pytest.raises(ValueError, match="stale snapshot"):
        workflow.evaluate(stale, now_utc=NOW + timedelta(minutes=1))
    assert len(ledger.active_alerts()) == 1
    assert ledger.event_history(ledger.active_alerts()[0]["alert_key"])[-1]["state"] == "active"


def test_recovery_review_does_not_close_until_clean_evaluation(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "incidents.sqlite")
    workflow = OperationalIncidentWorkflow(ledger)
    first = workflow.evaluate(snapshot(), now_utc=NOW)
    key = first["lifecycle"]["raised"][0]
    workflow.review_recovery(
        key, reviewer_id="human-reviewer", decision="recovered",
        reason="Retry condition corrected and evidence checked.",
        evidence_reference="incident:WP63-1", reviewed_at_utc=NOW + timedelta(minutes=1),
    )
    assert len(ledger.active_alerts()) == 1
    closed = workflow.evaluate(
        {"generated_at_utc": (NOW + timedelta(minutes=2)).isoformat(), "items": []},
        now_utc=NOW + timedelta(minutes=2),
    )
    assert closed["lifecycle"]["resolved"] == (key,)
    assert closed["active_incident_count"] == 0
    assert ledger.event_history(key)[-1]["state"] == "resolved"


def test_reappearing_incident_is_raised_again_after_resolution(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "incidents.sqlite")
    workflow = OperationalIncidentWorkflow(ledger)
    first = workflow.evaluate(snapshot(), now_utc=NOW)
    key = first["lifecycle"]["raised"][0]
    workflow.evaluate(
        {"generated_at_utc": (NOW + timedelta(minutes=1)).isoformat(), "items": []},
        now_utc=NOW + timedelta(minutes=1)
    )
    again = workflow.evaluate(
        snapshot(generated_at=NOW + timedelta(minutes=2)),
        now_utc=NOW + timedelta(minutes=2),
    )
    assert again["lifecycle"]["raised"] == (key,)
    assert [event["state"] for event in ledger.event_history(key)] == [
        "active", "resolved", "active"
    ]


def test_repeated_identical_evaluation_is_idempotent(tmp_path):
    ledger = EvidenceRetryAlertLedger(tmp_path / "incidents.sqlite")
    workflow = OperationalIncidentWorkflow(ledger)
    workflow.evaluate(snapshot(), now_utc=NOW)
    second = workflow.evaluate(snapshot(), now_utc=NOW)
    assert second["lifecycle"] == {"raised": (), "updated": (), "resolved": ()}
    assert len(ledger.active_alerts()) == 1

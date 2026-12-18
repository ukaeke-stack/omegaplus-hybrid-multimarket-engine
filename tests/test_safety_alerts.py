from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry
from omegaplus_engine.strategy.safety_alerts import SafetyAlertEvaluator
from omegaplus_engine.strategy.safety_incidents import SafetyIncidentJournal
from omegaplus_engine.strategy.safety_operations import SafetyOperationOutbox

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def test_evaluator_reports_unconfigured_monitoring_without_claiming_worker_is_dead(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "alerts.sqlite"))
    queue = SafetyOperationOutbox(registry)
    report = SafetyAlertEvaluator().evaluate(now=NOW, outbox=queue)
    assert report["alert_count"] == 1
    assert report["alerts"][0]["kind"] == "worker_monitoring_unconfigured"
    assert report["worker_health"]["monitoring_configured"] is False
    registry.close()


def test_evaluator_detects_stale_and_degraded_workers(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "workers.sqlite"))
    queue = SafetyOperationOutbox(registry)
    queue.record_worker_heartbeat("worker-stale", status="idle", now=NOW - timedelta(minutes=5))
    queue.record_worker_heartbeat("worker-bad", status="degraded", now=NOW)
    report = SafetyAlertEvaluator().evaluate(now=NOW + timedelta(seconds=1), outbox=queue)
    kinds = {(alert["kind"], alert["subject"]) for alert in report["alerts"]}
    assert ("worker_heartbeat_stale", "worker-stale") in kinds
    assert ("worker_degraded", "worker-bad") in kinds
    registry.close()


def test_evaluator_detects_dead_letters_expired_leases_and_old_queue_age(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "queue.sqlite"))
    queue = SafetyOperationOutbox(registry, max_attempts=1)
    queue.enqueue("market-dead", "suspended", reason="bad feed", actor="operator",
                  occurred_at_utc=NOW - timedelta(minutes=10))
    queue.enqueue("market-expired", "rejected", reason="bad provenance", actor="operator",
                  occurred_at_utc=NOW - timedelta(minutes=10))
    dead_claim = queue.claim("worker", now=NOW - timedelta(minutes=9), lease_seconds=600)
    queue.fail(dead_claim["operation_id"], dead_claim["lease_token"],
               error="permanent", retryable=False, now=NOW - timedelta(minutes=8))
    queue.claim("worker-expire", now=NOW - timedelta(minutes=7), lease_seconds=1)
    # Keep a separate pending item: dead-lettered items are not unresolved queue age.
    pending = queue.enqueue("market-old-pending", "suspended", reason="awaiting review", actor="operator",
                             occurred_at_utc=NOW - timedelta(minutes=10))
    # enqueue timestamps creation using wall-clock time; age audit is based on persisted creation time.
    registry._db.execute(
        "UPDATE safety_operations SET created_at_utc=? WHERE operation_id=?",
        ((NOW - timedelta(minutes=10)).isoformat().replace("+00:00", "Z"), pending["operation_id"]),
    )
    report = SafetyAlertEvaluator(
        oldest_unresolved_after_seconds=60,
    ).evaluate(now=NOW, outbox=queue)
    kinds = {alert["kind"] for alert in report["alerts"]}
    assert "dead_letter_operations" in kinds
    assert "expired_safety_leases" in kinds
    assert "safety_queue_age" in kinds
    registry.close()


def test_evaluator_detects_unresolved_incident_journal_entries(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "main.sqlite"))
    queue = SafetyOperationOutbox(registry)
    journal = SafetyIncidentJournal(str(tmp_path / "incidents.sqlite"))
    journal.record_unconfirmed(
        market_id="market-uncertain", requested_state="suspended",
        reason="primary store unavailable", actor="operator",
        source_database=str(tmp_path / "main.sqlite"),
        error=OSError("disk unavailable"), attempt_count=3, occurred_at_utc=NOW,
    )
    report = SafetyAlertEvaluator().evaluate(
        now=NOW, outbox=queue, incident_journal=journal,
    )
    alert = next(a for a in report["alerts"] if a["kind"] == "unresolved_safety_incidents")
    assert alert["details"]["count"] == 1
    assert report["incident_monitoring_configured"] is True
    journal.close()
    registry.close()


def test_alert_ids_are_stable_for_same_condition_and_sorted_by_severity(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "stable.sqlite"))
    queue = SafetyOperationOutbox(registry)
    evaluator = SafetyAlertEvaluator()
    first = evaluator.evaluate(now=NOW, outbox=queue)
    second = evaluator.evaluate(now=NOW + timedelta(seconds=2), outbox=queue)
    assert first["alerts"][0]["alert_id"] == second["alerts"][0]["alert_id"]
    assert [a["severity"] for a in first["alerts"]] == sorted(
        [a["severity"] for a in first["alerts"]],
        key=lambda severity: {"critical": 0, "warning": 1}.get(severity, 2),
    )
    registry.close()


@pytest.mark.parametrize("kwargs", [
    {"stale_after_seconds": 0},
    {"oldest_unresolved_after_seconds": float("nan")},
    {"incident_alert_threshold": 0},
    {"dead_letter_alert_threshold": True},
])
def test_evaluator_rejects_invalid_thresholds(kwargs):
    with pytest.raises(ValueError):
        SafetyAlertEvaluator(**kwargs)


def test_evaluator_rejects_naive_observation_time(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "naive.sqlite"))
    queue = SafetyOperationOutbox(registry)
    with pytest.raises(ValueError, match="timezone-aware"):
        SafetyAlertEvaluator().evaluate(now=datetime(2026, 12, 18), outbox=queue)
    registry.close()

from datetime import datetime, timedelta, timezone
import sqlite3

from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry
from omegaplus_engine.strategy.safety_operations import SafetyOperationOutbox
from omegaplus_engine.strategy.safety_worker import SafetyOperationWorker

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def test_worker_processes_one_request_and_returns_idle_when_empty(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "worker.sqlite"))
    queue = SafetyOperationOutbox(registry)
    request = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                            actor="safety-operator", occurred_at_utc=NOW)
    worker = SafetyOperationWorker(queue, worker_id="worker-a")
    result = worker.process_one(now=NOW + timedelta(seconds=1))
    assert result["status"] == "committed"
    assert result["operation_id"] == request["operation_id"]
    assert registry.get_state("over_2_5")["state"] == "suspended"
    assert worker.process_one(now=NOW + timedelta(seconds=2)) == {
        "status": "idle", "worker_id": "worker-a"
    }
    registry.close()


def test_worker_classifies_only_transient_sqlite_lock_as_retryable():
    from omegaplus_engine.strategy.safety_worker import _is_retryable_storage_error

    assert _is_retryable_storage_error(sqlite3.OperationalError("database is locked"))
    assert _is_retryable_storage_error(sqlite3.OperationalError("database is busy"))
    assert not _is_retryable_storage_error(sqlite3.OperationalError("no such table"))
    assert not _is_retryable_storage_error(ValueError("bad input"))



def test_status_summary_reports_expired_leases_and_dead_letters(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "health.sqlite"))
    queue = SafetyOperationOutbox(registry, max_attempts=1)
    queue.enqueue("market-a", "suspended", reason="alert", actor="operator",
                  occurred_at_utc=NOW)
    claimed = queue.claim("worker-a", now=NOW + timedelta(seconds=1), lease_seconds=1)
    summary = queue.status_summary(now=NOW + timedelta(seconds=3))
    assert summary["counts"]["leased"] == 1
    assert summary["expired_leases"] == 1
    assert summary["oldest_unresolved_age_seconds"] is not None
    assert summary["oldest_unresolved_age_seconds"] >= 0
    # A subsequent claim converts an exhausted expired lease to dead letter.
    assert queue.claim("worker-b", now=NOW + timedelta(seconds=4)) is None
    summary = queue.status_summary(now=NOW + timedelta(seconds=4))
    assert summary["counts"]["dead_letter"] == 1
    assert summary["expired_leases"] == 0
    registry.close()


def test_dead_letter_recovery_requires_actor_reason_and_evidence(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "requeue.sqlite"))
    queue = SafetyOperationOutbox(registry, max_attempts=1)
    request = queue.enqueue("market-b", "suspended", reason="alert", actor="operator",
                            occurred_at_utc=NOW)
    claim = queue.claim("worker-a", now=NOW + timedelta(seconds=1))
    dead = queue.fail(request["operation_id"], claim["lease_token"],
                      error="permanent failure", retryable=False,
                      now=NOW + timedelta(seconds=2))
    assert dead["status"] == "dead_letter"
    import pytest
    with pytest.raises(ValueError):
        queue.requeue_dead_letter(request["operation_id"], actor="system",
                                  reason="retry", evidence_reference="INC-1",
                                  occurred_at_utc=NOW + timedelta(seconds=3))
    with pytest.raises(ValueError):
        queue.requeue_dead_letter(request["operation_id"], actor="operator",
                                  reason="retry", evidence_reference="",
                                  occurred_at_utc=NOW + timedelta(seconds=3))
    reopened = queue.requeue_dead_letter(
        request["operation_id"], actor="safety-lead",
        reason="source outage resolved; retry approved",
        evidence_reference="INC-2026-0042",
        occurred_at_utc=NOW + timedelta(seconds=3),
    )
    assert reopened["status"] == "pending"
    assert reopened["attempts"] == 0
    history = queue.get(request["operation_id"])["events"]
    assert history[-1]["event_type"] == "operator_requeued"
    assert history[-1]["actor"] == "safety-lead"
    assert history[-1]["detail"]["evidence_reference"] == "INC-2026-0042"
    registry.close()

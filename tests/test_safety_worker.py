from datetime import datetime, timedelta, timezone
import sqlite3
import pytest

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


def test_worker_restart_recovers_expired_lease_from_durable_store(tmp_path):
    database = str(tmp_path / "restart.sqlite")
    registry_a = MarketEligibilityRegistry(database)
    queue_a = SafetyOperationOutbox(registry_a)
    request = queue_a.enqueue(
        "market-restart", "suspended", reason="integrity alert",
        actor="safety-operator", occurred_at_utc=NOW,
    )
    abandoned = queue_a.claim(
        "worker-before-restart", now=NOW, lease_seconds=5,
    )
    assert abandoned["operation_id"] == request["operation_id"]
    registry_a.close()

    # Simulate a fresh process opening the same durable database.
    registry_b = MarketEligibilityRegistry(database)
    queue_b = SafetyOperationOutbox(registry_b)
    worker = SafetyOperationWorker(queue_b, worker_id="worker-after-restart")
    early = worker.process_one(now=NOW + timedelta(seconds=4))
    assert early["status"] == "idle"
    recovered = worker.process_one(now=NOW + timedelta(seconds=6))
    assert recovered["status"] == "committed"
    assert recovered["operation_id"] == request["operation_id"]
    assert registry_b.get_state("market-restart")["state"] == "suspended"
    history = queue_b.get(request["operation_id"])["events"]
    assert [event["event_type"] for event in history] == [
        "requested", "claimed", "claimed", "committed"
    ]
    registry_b.close()


def test_two_worker_instances_on_separate_connections_process_request_once(tmp_path):
    database = str(tmp_path / "multi-connection.sqlite")
    registry_a = MarketEligibilityRegistry(database, lock_timeout_seconds=5)
    queue_a = SafetyOperationOutbox(registry_a)
    request = queue_a.enqueue(
        "market-concurrent", "rejected", reason="source provenance failed",
        actor="safety-operator", occurred_at_utc=NOW,
    )
    registry_b = MarketEligibilityRegistry(database, lock_timeout_seconds=5)
    queue_b = SafetyOperationOutbox(registry_b)
    workers = [
        SafetyOperationWorker(queue_a, worker_id="worker-a"),
        SafetyOperationWorker(queue_b, worker_id="worker-b"),
    ]
    barrier = __import__("threading").Barrier(3)
    results = []

    def run(worker):
        barrier.wait()
        results.append(worker.process_one(now=NOW + timedelta(seconds=1)))

    threads = [__import__("threading").Thread(target=run, args=(worker,))
               for worker in workers]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join(timeout=5)
        assert not thread.is_alive()

    assert sum(result["status"] == "committed" for result in results) == 1
    assert sum(result["status"] == "idle" for result in results) == 1
    operation = queue_a.get(request["operation_id"])
    assert operation["status"] == "committed"
    assert sum(event["event_type"] == "committed" for event in operation["events"]) == 1
    assert registry_a.get_state("market-concurrent")["state"] == "rejected"
    registry_a.close()
    registry_b.close()



def test_worker_propagates_claim_storage_outage_without_claiming_success():
    class UnavailableOutbox:
        def claim(self, *args, **kwargs):
            raise sqlite3.OperationalError("disk I/O error")

    worker = SafetyOperationWorker(UnavailableOutbox(), worker_id="worker-outage")
    import pytest
    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        worker.process_one(now=NOW)


def test_worker_propagates_readback_outage_after_completion_error():
    class OutboxWithUnavailableReadback:
        def __init__(self):
            self.fail_called = False

        def claim(self, *args, **kwargs):
            return {
                "operation_id": "operation-1",
                "lease_token": "lease-1",
            }

        def complete(self, *args, **kwargs):
            raise sqlite3.OperationalError("disk I/O error")

        def get(self, *args, **kwargs):
            raise sqlite3.OperationalError("unable to open database file")

        def fail(self, *args, **kwargs):
            self.fail_called = True
            raise AssertionError("failure handling must not run without durable readback")

    outbox = OutboxWithUnavailableReadback()
    worker = SafetyOperationWorker(outbox, worker_id="worker-outage")
    import pytest
    with pytest.raises(sqlite3.OperationalError, match="unable to open database file"):
        worker.process_one(now=NOW)
    assert outbox.fail_called is False



def test_worker_heartbeat_health_summary_marks_stale_and_keeps_latest_state(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "heartbeat.sqlite"))
    queue = SafetyOperationOutbox(registry)
    first = queue.record_worker_heartbeat(
        "worker-health", status="active", now=NOW,
        detail={"cycle": 1},
    )
    duplicate = queue.record_worker_heartbeat(
        "worker-health", status="active", now=NOW,
        detail={"cycle": 1},
    )
    assert first["heartbeat_id"] == duplicate["heartbeat_id"]

    queue.record_worker_heartbeat(
        "worker-health", status="idle", now=NOW + timedelta(seconds=20),
        detail={"last_result": "idle"},
    )
    fresh = queue.worker_health_summary(
        now=NOW + timedelta(seconds=30), stale_after_seconds=60,
    )
    assert fresh["monitoring_configured"] is True
    assert fresh["stale_workers"] == 0
    assert fresh["workers"][0]["status"] == "idle"
    assert fresh["workers"][0]["detail"] == {"last_result": "idle"}

    stale = queue.worker_health_summary(
        now=NOW + timedelta(seconds=100), stale_after_seconds=60,
    )
    assert stale["stale_workers"] == 1
    assert stale["workers"][0]["stale"] is True

    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._db.execute(
            "UPDATE safety_worker_heartbeats SET status='active' WHERE heartbeat_id=?",
            (first["heartbeat_id"],),
        )
    registry.close()


def test_worker_health_summary_distinguishes_unconfigured_monitoring(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "no-heartbeat.sqlite"))
    queue = SafetyOperationOutbox(registry)
    summary = queue.worker_health_summary(now=NOW)
    assert summary["monitoring_configured"] is False
    assert summary["workers"] == []
    assert summary["stale_workers"] == 0
    registry.close()


def test_worker_heartbeat_rejects_invalid_status_and_staleness_threshold(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "heartbeat-validation.sqlite"))
    queue = SafetyOperationOutbox(registry)
    import pytest
    with pytest.raises(ValueError, match="unknown worker heartbeat status"):
        queue.record_worker_heartbeat("worker-x", status="healthy", now=NOW)
    with pytest.raises(ValueError, match="stale_after_seconds"):
        queue.worker_health_summary(now=NOW, stale_after_seconds=0)
    registry.close()


def test_worker_exposes_explicit_supervisor_heartbeat(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "worker-api-heartbeat.sqlite"))
    queue = SafetyOperationOutbox(registry)
    worker = SafetyOperationWorker(queue, worker_id="worker-supervised")
    heartbeat = worker.heartbeat(
        now=NOW, status="active", detail={"supervisor_cycle": 7},
    )
    assert heartbeat["worker_id"] == "worker-supervised"
    summary = queue.worker_health_summary(now=NOW + timedelta(seconds=1))
    assert summary["workers"][0]["status"] == "active"
    assert summary["workers"][0]["detail"] == {"supervisor_cycle": 7}
    registry.close()

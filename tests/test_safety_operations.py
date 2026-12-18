from datetime import datetime, timedelta, timezone
import sqlite3
import threading

import pytest

from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry
from omegaplus_engine.strategy.safety_operations import SafetyOperationOutbox

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def make_outbox(tmp_path, **kwargs):
    registry = MarketEligibilityRegistry(str(tmp_path / "safety.sqlite"), lock_timeout_seconds=1)
    return registry, SafetyOperationOutbox(registry, **kwargs)


def test_request_is_durable_idempotent_and_does_not_confirm_before_commit(tmp_path):
    registry, queue = make_outbox(tmp_path)
    first = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                          actor="safety-operator", occurred_at_utc=NOW)
    again = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                          actor="safety-operator", occurred_at_utc=NOW)
    assert first["operation_id"] == again["operation_id"]
    assert first["status"] == "pending"
    assert registry.get_state("over_2_5")["state"] == "benchmark_blocked"
    registry.close()

    reopened = MarketEligibilityRegistry(str(tmp_path / "safety.sqlite"))
    recovered = SafetyOperationOutbox(reopened).get(first["operation_id"])
    assert recovered["status"] == "pending"
    assert [event["event_type"] for event in recovered["events"]] == ["requested"]
    reopened.close()


def test_worker_claim_and_completion_commit_state_and_outbox_atomically(tmp_path):
    registry, queue = make_outbox(tmp_path)
    requested = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                              actor="safety-operator", occurred_at_utc=NOW)
    claimed = queue.claim("worker-a", now=NOW)
    assert claimed["operation_id"] == requested["operation_id"]
    assert claimed["status"] == "leased"
    event = queue.complete(claimed["operation_id"], claimed["lease_token"],
                            committed_at=NOW + timedelta(seconds=1))
    operation = queue.get(claimed["operation_id"])
    assert event["state"] == "suspended"
    assert event["occurred_at_utc"] == (NOW + timedelta(seconds=1)).isoformat().replace("+00:00", "Z")
    assert operation["status"] == "committed"
    assert registry.get_state("over_2_5")["state"] == "suspended"
    assert [e["event_type"] for e in operation["events"]] == ["requested", "claimed", "committed"]
    registry.close()


def test_two_workers_cannot_claim_the_same_live_lease(tmp_path):
    registry, queue = make_outbox(tmp_path)
    request = queue.enqueue("btts", "suspended", reason="integrity alert",
                            actor="safety-operator", occurred_at_utc=NOW)
    barrier = threading.Barrier(3)
    claims = []

    def run(worker):
        barrier.wait()
        claims.append(queue.claim(worker, now=NOW))

    a = threading.Thread(target=run, args=("worker-a",))
    b = threading.Thread(target=run, args=("worker-b",))
    a.start()
    b.start()
    barrier.wait()
    a.join(timeout=2)
    b.join(timeout=2)
    assert sum(claim is not None for claim in claims) == 1
    assert next(claim for claim in claims if claim)["operation_id"] == request["operation_id"]
    registry.close()


def test_expired_lease_is_recovered_after_worker_crash(tmp_path):
    registry, queue = make_outbox(tmp_path)
    request = queue.enqueue("btts", "rejected", reason="invalid source provenance",
                            actor="safety-operator", occurred_at_utc=NOW)
    first = queue.claim("worker-crashed", now=NOW, lease_seconds=5)
    assert first["attempts"] == 1
    assert queue.claim("worker-b", now=NOW + timedelta(seconds=4)) is None
    recovered = queue.claim("worker-b", now=NOW + timedelta(seconds=6), lease_seconds=5)
    assert recovered["operation_id"] == request["operation_id"]
    assert recovered["attempts"] == 2
    with pytest.raises(PermissionError, match="lease"):
        queue.complete(request["operation_id"], first["lease_token"],
                       committed_at=NOW + timedelta(seconds=7))
    queue.complete(request["operation_id"], recovered["lease_token"],
                   committed_at=NOW + timedelta(seconds=8))
    assert registry.get_state("btts")["state"] == "rejected"
    registry.close()


def test_retryable_and_terminal_failures_are_distinguished(tmp_path):
    registry, queue = make_outbox(tmp_path, max_attempts=3,
                                  initial_backoff_seconds=2, max_backoff_seconds=10)
    request = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                            actor="safety-operator", occurred_at_utc=NOW)
    first = queue.claim("worker", now=NOW)
    retry = queue.fail(request["operation_id"], first["lease_token"],
                       error="database is locked", retryable=True, now=NOW)
    assert retry["status"] == "retry_wait"
    assert retry["next_retry_at_utc"] == (NOW + timedelta(seconds=2)).isoformat().replace("+00:00", "Z")
    assert queue.claim("worker", now=NOW + timedelta(seconds=1)) is None
    second = queue.claim("worker", now=NOW + timedelta(seconds=2))
    terminal = queue.fail(request["operation_id"], second["lease_token"],
                          error="invalid state transition", retryable=False,
                          now=NOW + timedelta(seconds=2))
    assert terminal["status"] == "dead_letter"
    assert registry.get_state("over_2_5")["state"] == "benchmark_blocked"
    registry.close()


def test_max_attempts_exhaustion_dead_letters_without_confirming_state(tmp_path):
    registry, queue = make_outbox(tmp_path, max_attempts=1)
    request = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                            actor="safety-operator", occurred_at_utc=NOW)
    claim = queue.claim("worker", now=NOW, lease_seconds=1)
    recovered = queue.claim("worker-2", now=NOW + timedelta(seconds=2))
    assert recovered is None
    result = queue.get(request["operation_id"])
    assert result["status"] == "dead_letter"
    assert registry.get_state("over_2_5")["state"] == "benchmark_blocked"
    registry.close()


def test_wrong_worker_cannot_complete_or_fail_an_operation(tmp_path):
    registry, queue = make_outbox(tmp_path)
    request = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                            actor="safety-operator", occurred_at_utc=NOW)
    claim = queue.claim("worker-a", now=NOW)
    with pytest.raises(PermissionError, match="lease"):
        queue.complete(request["operation_id"], "wrong-token", committed_at=NOW)
    with pytest.raises(PermissionError, match="lease"):
        queue.fail(request["operation_id"], "wrong-token", error="failure",
                   retryable=True, now=NOW)
    registry.close()


def test_request_rejects_non_safety_states_and_unaccountable_actors(tmp_path):
    registry, queue = make_outbox(tmp_path)
    with pytest.raises(ValueError, match="only suspended or rejected"):
        queue.enqueue("over_2_5", "approved", reason="bad", actor="reviewer",
                      occurred_at_utc=NOW)
    with pytest.raises(ValueError, match="accountable actor"):
        queue.enqueue("over_2_5", "suspended", reason="bad", actor="system",
                      occurred_at_utc=NOW)
    registry.close()


def test_outbox_audit_history_is_append_only(tmp_path):
    registry, queue = make_outbox(tmp_path)
    request = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                            actor="safety-operator", occurred_at_utc=NOW)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._db.execute("UPDATE safety_operation_events SET event_type='forged'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._db.execute("DELETE FROM safety_operation_events")
    assert queue.get(request["operation_id"])["events"][0]["event_type"] == "requested"
    registry.close()


def test_expired_lease_cannot_complete_or_fail_even_before_reclaim(tmp_path):
    registry, queue = make_outbox(tmp_path)
    request = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                            actor="safety-operator", occurred_at_utc=NOW)
    claim = queue.claim("worker-a", now=NOW, lease_seconds=2)
    expired_at = NOW + timedelta(seconds=3)
    with pytest.raises(PermissionError, match="expired"):
        queue.complete(request["operation_id"], claim["lease_token"],
                       committed_at=expired_at)
    with pytest.raises(PermissionError, match="expired"):
        queue.fail(request["operation_id"], claim["lease_token"], error="late failure",
                   retryable=True, now=expired_at)
    assert registry.get_state("over_2_5")["state"] == "benchmark_blocked"
    assert queue.get(request["operation_id"])["status"] == "leased"
    registry.close()


def test_state_event_and_outbox_commit_roll_back_together(tmp_path):
    registry, queue = make_outbox(tmp_path)
    request = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                            actor="safety-operator", occurred_at_utc=NOW)
    claim = queue.claim("worker-a", now=NOW)
    registry._db.execute("""
        CREATE TRIGGER force_outbox_commit_failure
        BEFORE UPDATE OF status ON safety_operations
        WHEN NEW.status = 'committed'
        BEGIN SELECT RAISE(ABORT, 'injected commit-path failure'); END
    """)
    with pytest.raises(sqlite3.IntegrityError, match="injected commit-path failure"):
        queue.complete(request["operation_id"], claim["lease_token"],
                       committed_at=NOW + timedelta(seconds=1))
    assert registry.get_state("over_2_5")["state"] == "benchmark_blocked"
    assert queue.get(request["operation_id"])["status"] == "leased"
    assert [event["event_type"] for event in queue.get(request["operation_id"])["events"]] == [
        "requested", "claimed"
    ]
    registry.close()

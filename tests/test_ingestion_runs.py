from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.strategy.ingestion_runs import DurableIngestionRunRegistry

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=UTC)
START = datetime(2026, 12, 13, tzinfo=UTC)
END = datetime(2026, 12, 14, tzinfo=UTC)
INPUT = "sha256:" + "a" * 64
OUTPUT = "sha256:" + "b" * 64


def create(registry, **overrides):
    values = {
        "idempotency_key": "results:over_2_5:2026-12-13:policy-v1",
        "input_fingerprint": INPUT,
        "policy_version": "results-policy-v1",
        "window_start_utc": START,
        "window_end_utc": END,
        "created_at_utc": NOW,
    }
    values.update(overrides)
    return registry.create_run(**values)


def test_create_is_durable_and_idempotent_across_restart(tmp_path):
    path = tmp_path / "runs.sqlite"
    first_registry = DurableIngestionRunRegistry(path)
    first = create(first_registry)
    assert first.status == "queued"
    first_registry.close()

    reopened = DurableIngestionRunRegistry(path)
    retry = create(reopened)
    assert retry.run_id == first.run_id
    assert retry.status == "queued"
    assert [event["event_type"] for event in reopened.list_events(first.run_id)] == ["queued"]
    reopened.close()


def test_idempotency_key_cannot_be_reused_for_different_input_or_policy():
    registry = DurableIngestionRunRegistry()
    first = create(registry)
    with pytest.raises(ValueError, match="different run identity"):
        create(registry, input_fingerprint="sha256:" + "c" * 64)
    with pytest.raises(ValueError, match="different run identity"):
        create(registry, policy_version="results-policy-v2")
    assert registry.get_run(first.run_id).status == "queued"
    registry.close()


def test_claim_lease_prevents_parallel_claims_and_stale_worker_completion():
    registry = DurableIngestionRunRegistry()
    run = create(registry)
    claimed = registry.claim_run(run.run_id, "worker-a", now_utc=NOW, lease_seconds=60)
    assert claimed.status == "running"
    assert claimed.attempts == 1
    assert registry.claim_run(run.run_id, "worker-b", now_utc=NOW + timedelta(seconds=30)) is None

    reclaimed = registry.claim_run(
        run.run_id, "worker-b", now_utc=NOW + timedelta(seconds=61), lease_seconds=60
    )
    assert reclaimed.lease_owner == "worker-b"
    assert reclaimed.attempts == 2
    with pytest.raises(ValueError, match="does not own"):
        registry.complete_run(run.run_id, "worker-a", OUTPUT,
                              now_utc=NOW + timedelta(seconds=62))
    completed = registry.complete_run(
        run.run_id, "worker-b", OUTPUT, now_utc=NOW + timedelta(seconds=70)
    )
    assert completed.status == "completed"
    assert completed.output_fingerprint == OUTPUT
    assert registry.claim_run(run.run_id, "worker-c", now_utc=NOW + timedelta(minutes=5)) is None
    registry.close()


def test_expired_lease_cannot_finish_even_before_another_worker_reclaims():
    registry = DurableIngestionRunRegistry()
    run = create(registry)
    registry.claim_run(run.run_id, "worker-a", now_utc=NOW, lease_seconds=10)
    with pytest.raises(ValueError, match="lease has expired"):
        registry.complete_run(
            run.run_id, "worker-a", OUTPUT, now_utc=NOW + timedelta(seconds=11)
        )
    registry.close()


def test_failed_run_can_retry_but_blocked_run_is_terminal():
    registry = DurableIngestionRunRegistry()
    retryable = create(registry)
    registry.claim_run(retryable.run_id, "worker-a", now_utc=NOW)
    failed = registry.fail_run(retryable.run_id, "worker-a", "temporary provider timeout",
                               now_utc=NOW + timedelta(seconds=5))
    assert failed.status == "failed"
    retried = registry.claim_run(retryable.run_id, "worker-b",
                                 now_utc=NOW + timedelta(seconds=6))
    assert retried.attempts == 2
    registry.block_run(retryable.run_id, "worker-b", "source consensus incomplete",
                       now_utc=NOW + timedelta(seconds=7))
    assert registry.claim_run(retryable.run_id, "worker-c",
                              now_utc=NOW + timedelta(seconds=8)) is None
    assert [e["event_type"] for e in registry.list_events(retryable.run_id)] == [
        "queued", "claimed", "failed", "claimed", "blocked"
    ]
    registry.close()


def test_run_identity_and_event_history_are_append_only():
    registry = DurableIngestionRunRegistry()
    run = create(registry)
    with pytest.raises(sqlite3.IntegrityError, match="identity is immutable"):
        registry._connection.execute(
            "UPDATE ingestion_runs SET policy_version='changed' WHERE run_id=?",
            (run.run_id,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute(
            "DELETE FROM ingestion_run_events WHERE run_id=?", (run.run_id,)
        )
    registry.close()


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("input_fingerprint", "not-a-fingerprint", "SHA-256"),
        ("window_start_utc", datetime(2026, 12, 13), "timezone-aware"),
        ("window_end_utc", START, "earlier"),
        ("idempotency_key", "  ", "non-empty"),
        ("policy_version", "", "non-empty"),
    ],
)
def test_invalid_run_identity_is_rejected(field, value, message):
    registry = DurableIngestionRunRegistry()
    with pytest.raises(ValueError, match=message):
        create(registry, **{field: value})
    registry.close()


def test_lease_and_completion_validation():
    registry = DurableIngestionRunRegistry()
    run = create(registry)
    with pytest.raises(ValueError, match="positive integer"):
        registry.claim_run(run.run_id, "worker-a", now_utc=NOW, lease_seconds=0)
    registry.claim_run(run.run_id, "worker-a", now_utc=NOW)
    with pytest.raises(ValueError, match="SHA-256"):
        registry.complete_run(run.run_id, "worker-a", "bad", now_utc=NOW)
    registry.close()


def test_expired_worker_lease_is_recovered_after_process_restart(tmp_path):
    path = tmp_path / "restart-recovery.sqlite"
    first = DurableIngestionRunRegistry(path)
    run = create(first)
    first.claim_run(run.run_id, "worker-before-crash", now_utc=NOW, lease_seconds=30)
    first.close()

    restarted = DurableIngestionRunRegistry(path)
    recovered = restarted.claim_run(
        run.run_id, "recovery-worker", now_utc=NOW + timedelta(seconds=31),
        lease_seconds=45,
    )
    assert recovered.status == "running"
    assert recovered.attempts == 2
    assert recovered.lease_owner == "recovery-worker"
    assert [event["event_type"] for event in restarted.list_events(run.run_id)] == [
        "queued", "claimed", "claimed"
    ]
    assert restarted.list_events(run.run_id)[-1]["payload"]["reclaimed_expired_lease"] is True
    restarted.close()


def test_separate_registry_connections_cannot_claim_same_live_lease(tmp_path):
    path = tmp_path / "two-workers.sqlite"
    first = DurableIngestionRunRegistry(path)
    second = DurableIngestionRunRegistry(path)
    run = create(first)
    claimed = first.claim_run(run.run_id, "worker-a", now_utc=NOW, lease_seconds=90)
    competing = second.claim_run(
        run.run_id, "worker-b", now_utc=NOW + timedelta(seconds=1), lease_seconds=90
    )
    assert claimed.lease_owner == "worker-a"
    assert competing is None
    first.close()
    second.close()

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.strategy.transactional_outbox import TransactionalOutbox


NOW = datetime(2026, 12, 17, 12, 0, tzinfo=timezone.utc)
NOW_TEXT = "2026-12-17T12:00:00Z"


def enqueue(outbox, event_id="event-1", *, max_attempts=3):
    return outbox.enqueue(
        account_id="acct-a", event_id=event_id, event_type="forecast.published",
        payload={"forecast_id": "forecast-1", "market": "over_2_5"},
        created_at_utc=NOW_TEXT, max_attempts=max_attempts,
    )


def test_enqueue_is_idempotent_and_conflicting_reuse_is_rejected():
    outbox = TransactionalOutbox()
    assert enqueue(outbox)["status"] == "event_enqueued"
    assert enqueue(outbox)["status"] == "existing_event_reused"
    with pytest.raises(ValueError, match="conflicting reuse"):
        outbox.enqueue(
            account_id="acct-a", event_id="event-1", event_type="forecast.changed",
            payload={"forecast_id": "different"}, created_at_utc=NOW_TEXT,
            max_attempts=3,
        )
    outbox.close()


def test_claim_acknowledgement_and_account_isolation():
    outbox = TransactionalOutbox()
    enqueue(outbox)
    claimed = outbox.claim(worker_id="worker-a", now=NOW, account_id="acct-a")
    assert len(claimed) == 1
    assert claimed[0].attempts == 1
    assert claimed[0].payload["market"] == "over_2_5"
    assert outbox.claim(worker_id="worker-b", now=NOW, account_id="acct-a") == []
    with pytest.raises(PermissionError, match="current matching lease"):
        outbox.acknowledge(
            account_id="acct-a", event_id="event-1", lease_token="wrong",
            delivered_at_utc=NOW_TEXT,
        )
    outbox.acknowledge(
        account_id="acct-a", event_id="event-1", lease_token=claimed[0].lease_token,
        delivered_at_utc=NOW_TEXT,
    )
    assert outbox.get_event(account_id="acct-a", event_id="event-1")["status"] == "delivered"
    assert [x["action"] for x in outbox.list_audit(
        account_id="acct-a", event_id="event-1"
    )] == ["enqueued", "claimed", "delivered"]
    outbox.close()


def test_failure_schedules_bounded_exponential_retry_then_dead_letters():
    outbox = TransactionalOutbox(base_retry_seconds=10, max_retry_seconds=30)
    enqueue(outbox, max_attempts=2)
    first = outbox.claim(worker_id="worker-a", now=NOW)[0]
    failed = outbox.fail(
        account_id="acct-a", event_id="event-1", lease_token=first.lease_token,
        error="provider timeout", failed_at_utc=NOW_TEXT,
    )
    assert failed["status"] == "retry_scheduled"
    assert outbox.claim(worker_id="worker-b", now=NOW) == []
    retry_time = datetime(2026, 12, 17, 12, 0, 10, tzinfo=timezone.utc)
    second = outbox.claim(worker_id="worker-b", now=retry_time)[0]
    assert second.attempts == 2
    dead = outbox.fail(
        account_id="acct-a", event_id="event-1", lease_token=second.lease_token,
        error="provider unavailable", failed_at_utc="2026-12-17T12:00:10Z",
    )
    assert dead["status"] == "dead_lettered"
    assert outbox.get_event(account_id="acct-a", event_id="event-1")["status"] == "dead"
    letters = outbox.list_dead_letters(account_id="acct-a")
    assert len(letters) == 1
    assert letters[0]["final_error"] == "provider unavailable"
    outbox.close()


def test_expired_lease_is_requeued_and_old_token_cannot_acknowledge():
    outbox = TransactionalOutbox()
    enqueue(outbox)
    first = outbox.claim(worker_id="worker-a", now=NOW, lease_seconds=5)[0]
    later = datetime(2026, 12, 17, 12, 0, 6, tzinfo=timezone.utc)
    second = outbox.claim(worker_id="worker-b", now=later)[0]
    assert second.attempts == 2
    with pytest.raises(PermissionError, match="current matching lease"):
        outbox.acknowledge(
            account_id="acct-a", event_id="event-1", lease_token=first.lease_token,
            delivered_at_utc=later.isoformat(),
        )
    outbox.acknowledge(
        account_id="acct-a", event_id="event-1", lease_token=second.lease_token,
        delivered_at_utc=later.isoformat(),
    )
    outbox.close()


def test_exhausted_expired_lease_moves_to_dead_letter_on_recovery():
    outbox = TransactionalOutbox()
    enqueue(outbox, max_attempts=1)
    outbox.claim(worker_id="worker-a", now=NOW, lease_seconds=5)
    later = datetime(2026, 12, 17, 12, 0, 6, tzinfo=timezone.utc)
    assert outbox.claim(worker_id="worker-b", now=later) == []
    assert outbox.get_event(account_id="acct-a", event_id="event-1")["status"] == "dead"
    assert len(outbox.list_dead_letters(account_id="acct-a")) == 1
    outbox.close()


def test_outbox_state_survives_database_restart(tmp_path):
    database = tmp_path / "outbox.sqlite"
    first = TransactionalOutbox(str(database))
    enqueue(first)
    claim = first.claim(worker_id="worker-a", now=NOW)[0]
    first.close()

    reopened = TransactionalOutbox(str(database))
    event = reopened.get_event(account_id="acct-a", event_id="event-1")
    assert event["status"] == "inflight"
    assert event["lease_token"] == claim.lease_token
    assert len(reopened.list_audit(account_id="acct-a", event_id="event-1")) == 2
    reopened.close()


def test_two_connections_cannot_claim_the_same_event_concurrently(tmp_path):
    database = tmp_path / "concurrent-outbox.sqlite"
    setup = TransactionalOutbox(str(database))
    enqueue(setup)
    setup.close()
    def claim(worker):
        # Each worker owns a connection created and closed in its own thread.
        outbox = TransactionalOutbox(str(database))
        try:
            return outbox.claim(worker_id=worker, now=NOW, limit=1)
        finally:
            outbox.close()

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, ["worker-left", "worker-right"]))
    assert sum(len(batch) for batch in results) == 1


def test_invalid_naive_clock_and_invalid_limits_are_rejected():
    outbox = TransactionalOutbox()
    enqueue(outbox)
    with pytest.raises(ValueError, match="timezone-aware"):
        outbox.claim(worker_id="worker", now=datetime(2026, 12, 17, 12, 0))
    with pytest.raises(ValueError, match="limit"):
        outbox.claim(worker_id="worker", now=NOW, limit=0)
    with pytest.raises(ValueError, match="timezone-aware"):
        outbox.acknowledge(
            account_id="acct-a", event_id="event-1", lease_token="token",
            delivered_at_utc="2026-12-17T12:00:00",
        )
    outbox.close()


def test_expired_lease_cannot_be_acknowledged_even_before_reclaim():
    outbox = TransactionalOutbox()
    enqueue(outbox)
    claimed = outbox.claim(worker_id="worker-a", now=NOW, lease_seconds=5)[0]
    expired_time = "2026-12-17T12:00:06Z"
    with pytest.raises(PermissionError, match="after its lease expired"):
        outbox.acknowledge(
            account_id="acct-a", event_id="event-1",
            lease_token=claimed.lease_token, delivered_at_utc=expired_time,
        )
    outbox.close()


def test_expired_lease_cannot_be_failed_by_stale_worker():
    outbox = TransactionalOutbox()
    enqueue(outbox)
    claimed = outbox.claim(worker_id="worker-a", now=NOW, lease_seconds=5)[0]
    with pytest.raises(PermissionError, match="after its lease expired"):
        outbox.fail(
            account_id="acct-a", event_id="event-1",
            lease_token=claimed.lease_token, error="late worker",
            failed_at_utc="2026-12-17T12:00:06Z",
        )
    outbox.close()


def test_outbox_event_identity_and_audit_records_are_append_only():
    outbox = TransactionalOutbox()
    enqueue(outbox, max_attempts=1)
    claimed = outbox.claim(worker_id="worker-a", now=NOW)[0]
    outbox.fail(
        account_id="acct-a", event_id="event-1", lease_token=claimed.lease_token,
        error="terminal failure", failed_at_utc=NOW_TEXT,
    )
    with pytest.raises(sqlite3.IntegrityError, match="identity is immutable"):
        outbox._db.execute(
            "UPDATE outbox_events SET event_type='tampered' "
            "WHERE account_id='acct-a' AND event_id='event-1'"
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        outbox._db.execute("DELETE FROM outbox_delivery_audit")
    with pytest.raises(Exception, match="append-only"):
        outbox._db.execute("DELETE FROM outbox_dead_letters")
    outbox.close()


def test_live_lease_can_be_extended_and_audit_is_appended():
    outbox = TransactionalOutbox()
    enqueue(outbox)
    claim = outbox.claim(worker_id="worker-a", now=NOW, lease_seconds=5)[0]
    renewed = outbox.extend_lease(
        account_id="acct-a", event_id="event-1", lease_token=claim.lease_token,
        renewed_at_utc="2026-12-17T12:00:04Z", lease_seconds=20,
    )
    assert renewed == {
        "status": "lease_extended",
        "event_id": "event-1",
        "lease_expires_at_utc": "2026-12-17T12:00:24Z",
    }
    event = outbox.get_event(account_id="acct-a", event_id="event-1")
    assert event["lease_expires_at_utc"] == "2026-12-17T12:00:24Z"
    assert outbox.list_audit(account_id="acct-a", event_id="event-1")[-1]["action"] == "lease_extended"
    outbox.close()


def test_expired_lease_cannot_be_renewed_by_old_worker():
    outbox = TransactionalOutbox()
    enqueue(outbox)
    claim = outbox.claim(worker_id="worker-a", now=NOW, lease_seconds=5)[0]
    with pytest.raises(PermissionError, match="expired lease cannot be renewed"):
        outbox.extend_lease(
            account_id="acct-a", event_id="event-1", lease_token=claim.lease_token,
            renewed_at_utc="2026-12-17T12:00:06Z", lease_seconds=30,
        )
    outbox.close()


def test_lease_renewal_rejects_wrong_token_and_non_extending_expiry():
    outbox = TransactionalOutbox()
    enqueue(outbox)
    claim = outbox.claim(worker_id="worker-a", now=NOW, lease_seconds=30)[0]
    with pytest.raises(PermissionError, match="current matching lease"):
        outbox.extend_lease(
            account_id="acct-a", event_id="event-1", lease_token="wrong",
            renewed_at_utc="2026-12-17T12:00:01Z", lease_seconds=60,
        )
    with pytest.raises(ValueError, match="must extend"):
        outbox.extend_lease(
            account_id="acct-a", event_id="event-1", lease_token=claim.lease_token,
            renewed_at_utc="2026-12-17T12:00:01Z", lease_seconds=10,
        )
    outbox.close()


def test_dead_letter_redrive_creates_new_identity_and_preserves_original_record():
    outbox = TransactionalOutbox()
    enqueue(outbox, max_attempts=1)
    claim = outbox.claim(worker_id="worker-a", now=NOW)[0]
    outbox.fail(
        account_id="acct-a", event_id="event-1", lease_token=claim.lease_token,
        error="terminal provider error", failed_at_utc=NOW_TEXT,
    )
    result = outbox.redrive_dead_letter(
        account_id="acct-a", event_id="event-1", new_event_id="event-1-redrive-1",
        redriven_at_utc="2026-12-17T12:05:00Z", max_attempts=2,
    )
    assert result == {
        "status": "redrive_created",
        "source_event_id": "event-1",
        "new_event_id": "event-1-redrive-1",
    }
    original = outbox.get_event(account_id="acct-a", event_id="event-1")
    redrive = outbox.get_event(account_id="acct-a", event_id="event-1-redrive-1")
    assert original["status"] == "dead"
    assert redrive["status"] == "pending"
    assert redrive["payload"] == original["payload"]
    assert len(outbox.list_dead_letters(account_id="acct-a")) == 1
    assert outbox.list_audit(account_id="acct-a", event_id="event-1")[-1]["detail"] == "event-1-redrive-1"
    assert outbox.list_audit(account_id="acct-a", event_id="event-1-redrive-1")[0]["detail"] == "event-1"
    outbox.close()


def test_dead_letter_redrive_rejects_non_dead_or_reused_identity():
    outbox = TransactionalOutbox()
    enqueue(outbox)
    with pytest.raises(ValueError, match="only a persisted dead-letter"):
        outbox.redrive_dead_letter(
            account_id="acct-a", event_id="event-1", new_event_id="event-1-redrive",
            redriven_at_utc=NOW_TEXT,
        )
    outbox.close()


def test_backup_creates_consistent_verified_snapshot_and_restores_state(tmp_path):
    database = tmp_path / "source.sqlite"
    backup = tmp_path / "backup" / "outbox-backup.sqlite"
    original = TransactionalOutbox(str(database))
    enqueue(original)
    original.claim(worker_id="worker-a", now=NOW)
    result = original.backup_to(str(backup))
    assert result["status"] == "backup_verified"
    assert result["integrity"] == "ok"
    assert result["foreign_key_errors"] == 0
    assert TransactionalOutbox.verify_database(str(backup))["status"] == "verified"

    restored = TransactionalOutbox(str(backup))
    event = restored.get_event(account_id="acct-a", event_id="event-1")
    assert event["status"] == "inflight"
    assert len(restored.list_audit(account_id="acct-a", event_id="event-1")) == 2
    restored.close()
    original.close()


def test_backup_rejects_empty_and_same_database_destination(tmp_path):
    database = tmp_path / "source.sqlite"
    outbox = TransactionalOutbox(str(database))
    with pytest.raises(ValueError, match="non-empty"):
        outbox.backup_to(" ")
    with pytest.raises(ValueError, match="differ"):
        outbox.backup_to(str(database))
    outbox.close()


def test_verify_database_rejects_missing_file(tmp_path):
    with pytest.raises(FileNotFoundError):
        TransactionalOutbox.verify_database(str(tmp_path / "missing.sqlite"))

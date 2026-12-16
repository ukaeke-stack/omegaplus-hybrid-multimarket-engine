from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.data.ingestion_ledger import ProviderIngestionLedger


T0 = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)


def test_enqueue_is_idempotent_and_preserves_first_run(tmp_path):
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        first = ledger.enqueue("openfootball", "commit:abc", now=T0)
        second = ledger.enqueue("openfootball", "commit:abc", now=T0 + timedelta(minutes=1))
        assert first.run_id == second.run_id
        assert second.status == "queued"
        assert len(ledger.list_events(first.run_id)) == 1


def test_idempotency_key_cannot_be_reused_for_another_source(tmp_path):
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        ledger.enqueue("provider-a", "same-key", now=T0)
        with pytest.raises(ValueError, match="another source"):
            ledger.enqueue("provider-b", "same-key", now=T0)


def test_claim_complete_and_event_history(tmp_path):
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        queued = ledger.enqueue("openfootball", "batch-1", now=T0)
        claim = ledger.claim_next("worker-1", now=T0, lease_seconds=60)
        assert claim is not None
        assert claim.run.run_id == queued.run_id
        assert claim.run.status == "running"
        completed = ledger.complete(
            queued.run_id, "worker-1", claim.lease_token,
            {"records_imported": 12}, now=T0 + timedelta(seconds=10),
        )
        assert completed.status == "succeeded"
        assert completed.result == {"records_imported": 12}
        assert completed.lease_owner is None
        assert [e["event_type"] for e in ledger.list_events(queued.run_id)] == [
            "enqueued", "claimed", "succeeded"
        ]
        assert ledger.claim_next("worker-2", now=T0 + timedelta(seconds=11)) is None


def test_only_one_worker_can_claim_a_run_across_connections(tmp_path):
    path = tmp_path / "runs.sqlite"
    first = ProviderIngestionLedger(path)
    second = ProviderIngestionLedger(path)
    try:
        queued = first.enqueue("provider", "one-run", now=T0)
        claim_a = first.claim_next("worker-a", now=T0, lease_seconds=60)
        claim_b = second.claim_next("worker-b", now=T0, lease_seconds=60)
        assert claim_a is not None
        assert claim_a.run.run_id == queued.run_id
        assert claim_b is None
    finally:
        first.close()
        second.close()


def test_failed_attempt_waits_for_exponential_backoff(tmp_path):
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        run = ledger.enqueue("provider", "retry-me", now=T0, max_attempts=3)
        first = ledger.claim_next("worker", now=T0)
        assert first is not None
        failed = ledger.fail(
            run.run_id, "worker", first.lease_token, "temporary outage",
            now=T0 + timedelta(seconds=1), base_delay_seconds=10,
        )
        assert failed.status == "retry_wait"
        assert failed.next_attempt_at == T0 + timedelta(seconds=11)
        assert ledger.claim_next("worker-2", now=T0 + timedelta(seconds=10)) is None
        second = ledger.claim_next("worker-2", now=T0 + timedelta(seconds=11))
        assert second is not None
        assert second.run.attempt_count == 2


def test_retry_limit_moves_run_to_terminal_failure(tmp_path):
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        run = ledger.enqueue("provider", "limited", now=T0, max_attempts=1)
        claim = ledger.claim_next("worker", now=T0)
        assert claim is not None
        failed = ledger.fail(run.run_id, "worker", claim.lease_token, "bad response", now=T0)
        assert failed.status == "failed"
        assert ledger.claim_next("worker-2", now=T0 + timedelta(days=1)) is None


def test_expired_lease_is_recovered_and_stale_worker_cannot_complete(tmp_path):
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        run = ledger.enqueue("provider", "expired", now=T0, max_attempts=3)
        first = ledger.claim_next("worker-a", now=T0, lease_seconds=5)
        assert first is not None
        second = ledger.claim_next("worker-b", now=T0 + timedelta(seconds=6), lease_seconds=30)
        assert second is not None
        assert second.run.run_id == run.run_id
        assert second.run.attempt_count == 2
        with pytest.raises(ValueError, match="active ingestion lease"):
            ledger.complete(run.run_id, "worker-a", first.lease_token, {}, now=T0 + timedelta(seconds=7))
        assert ledger.get_run(run.run_id).lease_owner == "worker-b"


def test_heartbeat_extends_lease_and_wrong_worker_is_rejected(tmp_path):
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        run = ledger.enqueue("provider", "heartbeat", now=T0)
        claim = ledger.claim_next("worker-a", now=T0, lease_seconds=5)
        assert claim is not None
        with pytest.raises(ValueError, match="active ingestion lease"):
            ledger.heartbeat(run.run_id, "worker-b", claim.lease_token, now=T0)
        extended = ledger.heartbeat(
            run.run_id, "worker-a", claim.lease_token,
            now=T0 + timedelta(seconds=4), lease_seconds=20,
        )
        assert extended.lease_expires_at == T0 + timedelta(seconds=24)


def test_lease_expires_at_boundary_is_rejected(tmp_path):
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        run = ledger.enqueue("provider", "boundary", now=T0)
        claim = ledger.claim_next("worker", now=T0, lease_seconds=5)
        assert claim is not None
        with pytest.raises(ValueError, match="expired"):
            ledger.complete(
                run.run_id, "worker", claim.lease_token, {},
                now=T0 + timedelta(seconds=5),
            )


def test_event_log_is_append_only(tmp_path):
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        run = ledger.enqueue("provider", "immutable-events", now=T0)
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            ledger._db.execute("UPDATE ingestion_events SET event_type = 'changed'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            ledger._db.execute("DELETE FROM ingestion_events")
        assert ledger.list_events(run.run_id)[0]["event_type"] == "enqueued"


def test_rejects_naive_timestamps_and_invalid_limits(tmp_path):
    with ProviderIngestionLedger(tmp_path / "runs.sqlite") as ledger:
        with pytest.raises(ValueError, match="timezone-aware"):
            ledger.enqueue("provider", "naive", now=datetime(2026, 12, 16))
        with pytest.raises(ValueError, match="positive integer"):
            ledger.enqueue("provider", "zero-attempts", now=T0, max_attempts=0)
        with pytest.raises(ValueError, match="positive integer"):
            ledger.claim_next("worker", now=T0, lease_seconds=0)

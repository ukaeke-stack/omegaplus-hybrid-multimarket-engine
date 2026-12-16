from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.transactional_outbox import OutboxConflict, TransactionalOutbox

UTC = timezone.utc
BASE = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def test_enqueue_atomically_persists_payload_and_pending_delivery(tmp_path):
    path = tmp_path / "outbox.sqlite"
    store = TransactionalOutbox(path)
    item = store.enqueue("forecast-001", {"fixture": "fx-1", "market": "over_2_5"}, now=BASE)
    assert item["state"] == "pending"
    assert item["attempts"] == 0
    assert [event["event_type"] for event in item["events"]] == ["queued"]
    store.close()

    reopened = TransactionalOutbox(path)
    restored = reopened.get(item["item_id"])
    assert restored["payload"] == {"fixture": "fx-1", "market": "over_2_5"}
    assert restored["state"] == "pending"
    reopened.close()


def test_enqueue_retry_is_idempotent_but_payload_conflict_is_rejected():
    store = TransactionalOutbox()
    first = store.enqueue("same-key", {"value": 1}, now=BASE)
    again = store.enqueue("same-key", {"value": 1}, now=BASE + timedelta(seconds=2))
    assert first["item_id"] == again["item_id"]
    assert len(again["events"]) == 1
    with pytest.raises(OutboxConflict, match="different payload"):
        store.enqueue("same-key", {"value": 2}, now=BASE)
    store.close()


def test_claim_and_acknowledge_delivery_requires_current_lease():
    store = TransactionalOutbox()
    queued = store.enqueue("claim-1", {"fixture": "fx-2"}, now=BASE)
    claim = store.claim("worker-a", lease_seconds=30, now=BASE + timedelta(seconds=1))
    assert claim["item_id"] == queued["item_id"]
    assert claim["attempts"] == 1
    delivered = store.acknowledge(
        claim["item_id"], claim["lease_token"], worker="worker-a",
        external_receipt="remote-42", now=BASE + timedelta(seconds=2),
    )
    assert delivered["state"] == "delivered"
    assert delivered["events"][-1]["event_type"] == "delivered"
    assert store.claim("worker-b", now=BASE + timedelta(seconds=3)) is None
    store.close()


def test_expired_lease_is_reclaimed_and_old_worker_cannot_acknowledge():
    store = TransactionalOutbox()
    queued = store.enqueue("lease-expiry", {"fixture": "fx-3"}, now=BASE)
    old = store.claim("worker-old", lease_seconds=5, now=BASE + timedelta(seconds=1))
    fresh = store.claim("worker-new", lease_seconds=20, now=BASE + timedelta(seconds=7))
    assert fresh["item_id"] == queued["item_id"]
    assert fresh["lease_token"] != old["lease_token"]
    with pytest.raises(OutboxConflict, match="expired, or owned"):
        store.acknowledge(
            old["item_id"], old["lease_token"], worker="worker-old",
            external_receipt="late", now=BASE + timedelta(seconds=8),
        )
    assert store.get(queued["item_id"])["lease_owner"] == "worker-new"
    store.close()


def test_expired_lease_cannot_be_acknowledged_before_reclaim():
    store = TransactionalOutbox()
    store.enqueue("expired-before-reclaim", {"fixture": "fx-4"}, now=BASE)
    claim = store.claim("worker-a", lease_seconds=5, now=BASE + timedelta(seconds=1))
    with pytest.raises(OutboxConflict, match="expired, or owned"):
        store.acknowledge(
            claim["item_id"], claim["lease_token"], worker="worker-a",
            external_receipt="too-late", now=BASE + timedelta(seconds=7),
        )
    store.close()


def test_retry_backoff_and_dead_letter_after_max_attempts():
    store = TransactionalOutbox()
    queued = store.enqueue("retry-1", {"fixture": "fx-5"}, now=BASE)
    first = store.claim("worker-a", now=BASE)
    pending = store.retry_or_dead_letter(
        first["item_id"], first["lease_token"], worker="worker-a",
        error="temporary timeout", retry_after_seconds=10, max_attempts=2,
        now=BASE + timedelta(seconds=1),
    )
    assert pending["state"] == "pending"
    assert pending["available_at"] == (BASE + timedelta(seconds=11)).isoformat().replace("+00:00", "Z")
    assert store.claim("worker-b", now=BASE + timedelta(seconds=10)) is None

    second = store.claim("worker-b", now=BASE + timedelta(seconds=11))
    dead = store.retry_or_dead_letter(
        second["item_id"], second["lease_token"], worker="worker-b",
        error="retry limit reached", retry_after_seconds=0, max_attempts=2,
        now=BASE + timedelta(seconds=12),
    )
    assert dead["state"] == "dead_letter"
    assert dead["attempts"] == 2
    assert dead["events"][-1]["event_type"] == "dead_letter"
    store.close()


def test_stale_lease_token_cannot_schedule_retry():
    store = TransactionalOutbox()
    store.enqueue("stale-token", {"fixture": "fx-6"}, now=BASE)
    claim = store.claim("worker-a", now=BASE)
    with pytest.raises(OutboxConflict, match="stale, expired, or owned"):
        store.retry_or_dead_letter(
            claim["item_id"], "not-the-token", worker="worker-a",
            error="nope", now=BASE + timedelta(seconds=1),
        )
    store.close()


def test_concurrent_claims_cannot_lease_same_item(tmp_path):
    import threading

    path = tmp_path / "concurrent.sqlite"
    setup = TransactionalOutbox(path)
    setup.enqueue("concurrent-1", {"fixture": "fx-7"}, now=BASE)
    setup.close()
    barrier = threading.Barrier(2)
    results = []

    def claim(worker):
        db = TransactionalOutbox(path)
        barrier.wait()
        results.append(db.claim(worker, lease_seconds=30, now=BASE + timedelta(seconds=1)))
        db.close()

    a = threading.Thread(target=claim, args=("worker-a",))
    b = threading.Thread(target=claim, args=("worker-b",))
    a.start()
    b.start()
    a.join()
    b.join()
    leases = [result for result in results if result is not None]
    assert len(leases) == 1
    assert len({lease["lease_token"] for lease in leases}) == 1


def test_naive_timestamp_and_invalid_payload_are_rejected():
    store = TransactionalOutbox()
    with pytest.raises(ValueError, match="timezone-aware"):
        store.enqueue("naive", {"ok": True}, now=BASE.replace(tzinfo=None))
    with pytest.raises(ValueError, match="finite JSON"):
        store.enqueue("nan", {"score": float("nan")}, now=BASE)
    store.close()


def test_outbox_audit_events_cannot_be_mutated():
    store = TransactionalOutbox()
    item = store.enqueue("immutable-events", {"fixture": "fx-8"}, now=BASE)
    with pytest.raises(Exception, match="outbox events are append-only"):
        store._db.execute("DELETE FROM outbox_events WHERE item_id=?", (item["item_id"],))
    store.close()

def test_expired_lease_cannot_be_released_for_retry():
    store = TransactionalOutbox()
    store.enqueue("expired-retry", {"fixture": "fx-9"}, now=BASE)
    claim = store.claim("worker-a", lease_seconds=5, now=BASE + timedelta(seconds=1))
    with pytest.raises(OutboxConflict, match="expired, or owned"):
        store.retry_or_dead_letter(
            claim["item_id"], claim["lease_token"], worker="worker-a",
            error="late retry", now=BASE + timedelta(seconds=7),
        )
    assert store.get(claim["item_id"])["state"] == "leased"
    store.close()

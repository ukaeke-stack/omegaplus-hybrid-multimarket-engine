"""Failure-injection and recovery tests for the standalone outbox.

These tests use only temporary SQLite databases and a test-only idempotent
publisher. They do not exercise or imply a production delivery integration.
"""
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.transactional_outbox import TransactionalOutbox

UTC = timezone.utc
T0 = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


class IdempotentFakePublisher:
    """Simulate a remote publisher that deduplicates by stable outbox item ID."""

    def __init__(self):
        self.calls = []
        self.effects = {}

    def publish(self, item_id, payload):
        self.calls.append(item_id)
        if item_id not in self.effects:
            self.effects[item_id] = {
                "receipt": "fake-" + item_id[:12],
                "payload": payload,
            }
        return self.effects[item_id]["receipt"]


def test_process_restart_after_enqueue_preserves_pending_item(tmp_path):
    path = tmp_path / "restart-after-enqueue.sqlite"
    first = TransactionalOutbox(path)
    queued = first.enqueue("restart-enqueue", {"forecast": "f-1"}, now=T0)
    first.close()  # process termination after durable commit

    recovered = TransactionalOutbox(path)
    item = recovered.get(queued["item_id"])
    assert item["state"] == "pending"
    assert item["payload"] == {"forecast": "f-1"}
    assert [event["event_type"] for event in item["events"]] == ["queued"]
    recovered.close()


def test_restart_after_claim_reclaims_same_item_with_new_lease(tmp_path):
    path = tmp_path / "restart-after-claim.sqlite"
    first = TransactionalOutbox(path)
    queued = first.enqueue("restart-claim", {"forecast": "f-2"}, now=T0)
    old = first.claim("worker-before-crash", lease_seconds=5, now=T0 + timedelta(seconds=1))
    first.close()  # worker dies before making a network request

    recovered = TransactionalOutbox(path)
    assert recovered.get(queued["item_id"])["state"] == "leased"
    assert recovered.claim("worker-too-early", now=T0 + timedelta(seconds=5)) is None
    new = recovered.claim("worker-recovery", now=T0 + timedelta(seconds=7))
    assert new["item_id"] == old["item_id"] == queued["item_id"]
    assert new["lease_token"] != old["lease_token"]
    assert new["attempts"] == 2
    recovered.close()


def test_ambiguous_remote_acceptance_requires_publisher_idempotency(tmp_path):
    path = tmp_path / "ambiguous-delivery.sqlite"
    publisher = IdempotentFakePublisher()

    first = TransactionalOutbox(path)
    queued = first.enqueue("ambiguous-accept", {"forecast": "f-3"}, now=T0)
    claim = first.claim("worker-one", lease_seconds=5, now=T0 + timedelta(seconds=1))
    receipt_before_crash = publisher.publish(claim["item_id"], claim["payload"])
    first.close()  # remote accepted; worker crashes before local acknowledgement

    recovered = TransactionalOutbox(path)
    retry = recovered.claim("worker-two", lease_seconds=10, now=T0 + timedelta(seconds=7))
    assert retry["item_id"] == queued["item_id"]
    # Recovery must reuse the stable idempotency identity; the fake remote
    # returns the original receipt rather than applying a second side effect.
    receipt_after_replay = publisher.publish(retry["item_id"], retry["payload"])
    assert receipt_after_replay == receipt_before_crash
    assert len(publisher.calls) == 2  # two requests were attempted
    assert len(publisher.effects) == 1  # one simulated remote effect
    delivered = recovered.acknowledge(
        retry["item_id"], retry["lease_token"], worker="worker-two",
        external_receipt=receipt_after_replay, now=T0 + timedelta(seconds=8),
    )
    assert delivered["state"] == "delivered"
    recovered.close()


def test_enqueue_rolls_back_item_when_audit_event_insert_fails():
    store = TransactionalOutbox()
    store._db.executescript("""
        CREATE TRIGGER inject_event_failure
        BEFORE INSERT ON outbox_events
        BEGIN SELECT RAISE(ABORT, 'injected audit write failure'); END;
    """)
    with pytest.raises(Exception, match="injected audit write failure"):
        store.enqueue("audit-failure", {"forecast": "f-4"}, now=T0)

    item_id = __import__("hashlib").sha256(
        b"omegaplus-outbox:audit-failure"
    ).hexdigest()
    with pytest.raises(KeyError):
        store.get(item_id)
    count = store._db.execute("SELECT COUNT(*) FROM outbox_items").fetchone()[0]
    assert count == 0
    store.close()


def test_claim_rolls_back_lease_when_claim_event_cannot_be_written():
    store = TransactionalOutbox()
    queued = store.enqueue("claim-audit-failure", {"forecast": "f-5"}, now=T0)
    store._db.executescript("""
        CREATE TRIGGER inject_claim_event_failure
        BEFORE INSERT ON outbox_events
        WHEN NEW.event_type = 'claimed'
        BEGIN SELECT RAISE(ABORT, 'injected claim audit failure'); END;
    """)
    with pytest.raises(Exception, match="injected claim audit failure"):
        store.claim("worker", now=T0 + timedelta(seconds=1))

    item = store.get(queued["item_id"])
    assert item["state"] == "pending"
    assert item["attempts"] == 0
    assert [event["event_type"] for event in item["events"]] == ["queued"]
    store.close()

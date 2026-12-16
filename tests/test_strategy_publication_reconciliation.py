from datetime import datetime, timezone

import pytest

from omegaplus_engine.strategy.publication_receipts import PublicationReceiptStore
from omegaplus_engine.strategy.publication_reconciliation import (
    PublicationReconciliationError,
    reconcile_publication,
)
from omegaplus_engine.strategy.transactional_outbox import TransactionalOutbox

NOW = datetime(2026, 12, 16, 12, 0, tzinfo=timezone.utc)


def make_stores():
    return PublicationReceiptStore(), TransactionalOutbox()


def seed_pair(receipts, outbox, key="shared-1", payload=None):
    value = payload or {"fixture": "fixture-1", "market": "over_2_5"}
    receipt = receipts.prepare(key, value, actor="test", occurred_at_utc=NOW)
    item = outbox.enqueue(key, value, now=NOW)
    return receipt, item


def test_prepared_receipt_and_pending_outbox_are_consistent():
    receipts, outbox = make_stores()
    seed_pair(receipts, outbox)
    result = reconcile_publication(receipts, outbox, "shared-1")
    assert result["consistent"] is True
    assert result["receipt_status"] == "prepared"
    assert result["outbox_state"] == "pending"
    assert result["repair_performed"] is False
    receipts.close()
    outbox.close()


def test_prepared_receipt_and_active_lease_are_consistent():
    receipts, outbox = make_stores()
    _, item = seed_pair(receipts, outbox)
    outbox.claim("worker", now=NOW)
    result = reconcile_publication(receipts, outbox, "shared-1")
    assert result["consistent"] is True
    assert result["outbox_state"] == "leased"
    receipts.close()
    outbox.close()


def test_submitted_receipt_and_delivered_outbox_are_consistent():
    receipts, outbox = make_stores()
    receipt, item = seed_pair(receipts, outbox)
    claim = outbox.claim("worker", now=NOW)
    outbox.acknowledge(item["item_id"], claim["lease_token"], worker="worker",
                       external_receipt="remote-1", now=NOW)
    receipts.record_delivery_event(receipt["receipt_id"], "submitted", actor="publisher",
                                   details={"external_receipt": "remote-1"}, occurred_at_utc=NOW)
    result = reconcile_publication(receipts, outbox, "shared-1")
    assert result["consistent"] is True
    assert result["receipt_status"] == "submitted"
    assert result["outbox_state"] == "delivered"
    receipts.close()
    outbox.close()


def test_payload_mismatch_is_reported_without_mutating_either_store():
    receipts, outbox = make_stores()
    seed_pair(receipts, outbox, payload={"fixture": "same"})
    # Independent stores can diverge if callers do not share the exact payload.
    outbox.close()
    outbox = TransactionalOutbox()
    outbox.enqueue("shared-1", {"fixture": "different"}, now=NOW)
    result = reconcile_publication(receipts, outbox, "shared-1")
    assert result["consistent"] is False
    assert "payload_mismatch" in result["finding_codes"]
    assert result["repair_performed"] is False
    assert receipts.get_by_idempotency_key("shared-1")["payload"] == {"fixture": "same"}
    assert outbox.get_by_idempotency_key("shared-1")["payload"] == {"fixture": "different"}
    receipts.close()
    outbox.close()


def test_missing_record_is_reported_not_repaired():
    receipts, outbox = make_stores()
    outbox.enqueue("outbox-only", {"fixture": "fx"}, now=NOW)
    result = reconcile_publication(receipts, outbox, "outbox-only")
    assert result["consistent"] is False
    assert result["finding_codes"] == ["receipt_missing"]
    assert result["repair_performed"] is False
    receipts.close()
    outbox.close()


def test_terminal_state_mismatch_is_reported():
    receipts, outbox = make_stores()
    receipt, item = seed_pair(receipts, outbox)
    claim = outbox.claim("worker", now=NOW)
    outbox.acknowledge(item["item_id"], claim["lease_token"], worker="worker",
                       external_receipt="remote-2", now=NOW)
    result = reconcile_publication(receipts, outbox, "shared-1")
    assert result["consistent"] is False
    assert "lifecycle_state_mismatch" in result["finding_codes"]
    assert result["receipt_status"] == "prepared"
    assert result["outbox_state"] == "delivered"
    receipts.close()
    outbox.close()


def test_invalid_key_is_rejected():
    receipts, outbox = make_stores()
    with pytest.raises(PublicationReconciliationError, match="non-empty"):
        reconcile_publication(receipts, outbox, " ")
    receipts.close()
    outbox.close()

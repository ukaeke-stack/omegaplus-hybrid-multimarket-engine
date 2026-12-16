from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.publication_receipts import (
    IdempotencyConflict,
    PublicationReceiptStore,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


def test_prepare_is_durable_and_identical_retry_returns_same_receipt(tmp_path):
    path = tmp_path / "publication.sqlite"
    store = PublicationReceiptStore(path)
    payload = {"fixture_id": "fixture-1", "probability": 0.72}
    first = store.prepare("request-001", payload, actor="release-service", occurred_at_utc=NOW)
    second = store.prepare("request-001", payload, actor="release-service", occurred_at_utc=NOW)
    assert first["receipt_id"] == second["receipt_id"]
    assert first["status"] == "prepared"
    assert len(second["events"]) == 1
    store.close()

    reopened = PublicationReceiptStore(path)
    restored = reopened.get_receipt(first["receipt_id"])
    assert restored["payload"] == payload
    assert restored["payload_fingerprint"] == first["payload_fingerprint"]
    assert restored["status"] == "prepared"
    reopened.close()


def test_idempotency_key_cannot_be_reused_for_different_payload():
    store = PublicationReceiptStore()
    store.prepare("same-key", {"value": 1}, actor="operator", occurred_at_utc=NOW)
    with pytest.raises(IdempotencyConflict, match="different payload"):
        store.prepare("same-key", {"value": 2}, actor="operator", occurred_at_utc=NOW)
    store.close()


def test_delivery_event_is_append_only_and_idempotent_for_identical_retry():
    store = PublicationReceiptStore()
    prepared = store.prepare("request-002", {"fixture_id": "fixture-2"}, actor="operator", occurred_at_utc=NOW)
    first = store.record_delivery_event(
        prepared["receipt_id"], "submitted", actor="publisher",
        details={"external_receipt": "remote-123"},
        occurred_at_utc=NOW + timedelta(seconds=1),
    )
    retry = store.record_delivery_event(
        prepared["receipt_id"], "submitted", actor="publisher",
        details={"external_receipt": "remote-123"},
        occurred_at_utc=NOW + timedelta(seconds=1),
    )
    assert first["status"] == "submitted"
    assert retry["events"] == first["events"]
    assert len(retry["events"]) == 2
    store.close()


def test_conflicting_terminal_delivery_event_is_rejected():
    store = PublicationReceiptStore()
    prepared = store.prepare("request-003", {"fixture_id": "fixture-3"}, actor="operator", occurred_at_utc=NOW)
    store.record_delivery_event(
        prepared["receipt_id"], "failed", actor="publisher",
        details={"reason": "timeout"}, occurred_at_utc=NOW + timedelta(seconds=1),
    )
    with pytest.raises(IdempotencyConflict, match="terminal delivery event"):
        store.record_delivery_event(
            prepared["receipt_id"], "submitted", actor="publisher",
            details={"external_receipt": "late"}, occurred_at_utc=NOW + timedelta(seconds=2),
        )
    store.close()


def test_same_terminal_event_with_different_details_is_conflict():
    store = PublicationReceiptStore()
    prepared = store.prepare("request-004", {"fixture_id": "fixture-4"}, actor="operator", occurred_at_utc=NOW)
    store.record_delivery_event(
        prepared["receipt_id"], "submitted", actor="publisher",
        details={"external_receipt": "receipt-a"}, occurred_at_utc=NOW + timedelta(seconds=1),
    )
    with pytest.raises(IdempotencyConflict, match="different content"):
        store.record_delivery_event(
            prepared["receipt_id"], "submitted", actor="publisher",
            details={"external_receipt": "receipt-b"}, occurred_at_utc=NOW + timedelta(seconds=1),
        )
    store.close()


def test_unknown_receipt_and_invalid_events_are_rejected():
    store = PublicationReceiptStore()
    with pytest.raises(KeyError, match="unknown publication receipt"):
        store.record_delivery_event("missing", "submitted", actor="publisher")
    with pytest.raises(ValueError, match="event_type"):
        store.record_delivery_event("missing", "prepared", actor="publisher")
    store.close()


def test_naive_timestamps_and_non_finite_payloads_are_rejected():
    store = PublicationReceiptStore()
    with pytest.raises(ValueError, match="timezone-aware"):
        store.prepare("request-005", {"ok": True}, actor="operator", occurred_at_utc=NOW.replace(tzinfo=None))
    with pytest.raises(ValueError, match="finite JSON"):
        store.prepare("request-006", {"probability": float("nan")}, actor="operator", occurred_at_utc=NOW)
    store.close()


def test_receipt_and_event_rows_cannot_be_updated_or_deleted():
    store = PublicationReceiptStore()
    prepared = store.prepare("request-007", {"fixture_id": "fixture-7"}, actor="operator", occurred_at_utc=NOW)
    with pytest.raises(Exception, match="publication intents are immutable"):
        store._connection.execute(
            "UPDATE publication_intents SET actor = 'changed' WHERE receipt_id = ?",
            (prepared["receipt_id"],),
        )
    with pytest.raises(Exception, match="publication events are append-only"):
        store._connection.execute(
            "DELETE FROM publication_events WHERE receipt_id = ?",
            (prepared["receipt_id"],),
        )
    store.close()


def test_delivery_event_cannot_precede_intent_timestamp():
    store = PublicationReceiptStore()
    prepared = store.prepare("request-008", {"fixture_id": "fixture-8"}, actor="operator", occurred_at_utc=NOW)
    with pytest.raises(ValueError, match="cannot precede publication intent"):
        store.record_delivery_event(
            prepared["receipt_id"], "submitted", actor="publisher",
            details={"external_receipt": "too-early"},
            occurred_at_utc=NOW - timedelta(seconds=1),
        )
    assert store.get_receipt(prepared["receipt_id"])["status"] == "prepared"
    store.close()

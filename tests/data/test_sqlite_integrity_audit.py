from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.data.integrity_audit import (
    AuditEvent, AuditEventType, ReviewDisposition,
)
from omegaplus_engine.data.sqlite_integrity_audit import SQLiteIntegrityAuditStore

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def make_event(event_id, **overrides):
    values = {
        "event_id": event_id,
        "event_type": AuditEventType.PROVIDER_INCIDENT,
        "occurred_at_utc": NOW,
        "source_id": "provider-a",
        "retrieval_ids": ("retrieval-1",),
        "incident_ids": ("incident-1",),
        "fixture_ids": ("fixture-1",),
        "disposition": ReviewDisposition.UNREVIEWED,
    }
    values.update(overrides)
    return AuditEvent(**values)


def test_append_persists_and_reloads_verified_chain(tmp_path):
    path = tmp_path / "audit.sqlite"
    store = SQLiteIntegrityAuditStore(path)
    first = store.append(make_event("event-1"))
    second = store.append(make_event(
        "event-2",
        event_type=AuditEventType.REVIEW_DISPOSITION,
        disposition=ReviewDisposition.RESOLVED,
        reviewer_ref="reviewer:ops",
        evidence_refs=("case:123",),
    ))
    reloaded = SQLiteIntegrityAuditStore(path).load()
    assert len(first.entries) == 1
    assert len(second.entries) == 2
    assert reloaded == second
    assert reloaded.verify()
    assert reloaded.head_hash == second.head_hash


def test_duplicate_event_id_is_rejected_without_mutating_store(tmp_path):
    store = SQLiteIntegrityAuditStore(tmp_path / "audit.sqlite")
    store.append(make_event("event-1"))
    with pytest.raises(ValueError, match="duplicate event_id"):
        store.append(make_event("event-1"))
    assert len(store.load().entries) == 1


def test_database_rejects_update_and_delete(tmp_path):
    path = tmp_path / "audit.sqlite"
    store = SQLiteIntegrityAuditStore(path)
    store.append(make_event("event-1"))
    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE integrity_audit_entries SET event_id='changed' WHERE sequence=1")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM integrity_audit_entries WHERE sequence=1")


def test_tampered_persisted_payload_fails_closed(tmp_path):
    path = tmp_path / "audit.sqlite"
    store = SQLiteIntegrityAuditStore(path)
    store.append(make_event("event-1"))
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER integrity_audit_no_update")
        connection.execute(
            "UPDATE integrity_audit_entries SET event_json=? WHERE sequence=1",
            ('{"event_id":"forged"}',),
        )
    with pytest.raises((ValueError, KeyError, TypeError)):
        store.load()


def test_invalid_timeout_is_rejected(tmp_path):
    with pytest.raises(ValueError, match="timeout_seconds"):
        SQLiteIntegrityAuditStore(tmp_path / "audit.sqlite", timeout_seconds=0)


def test_concurrent_appends_are_serialized(tmp_path):
    store = SQLiteIntegrityAuditStore(tmp_path / "audit.sqlite")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda i: store.append(make_event(f"event-{i}")), range(1, 9)))
    ledger = store.load()
    assert len(ledger.entries) == 8
    assert ledger.verify()
    assert len({entry.event.event_id for entry in ledger.entries}) == 8

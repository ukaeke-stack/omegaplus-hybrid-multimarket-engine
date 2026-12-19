from dataclasses import replace
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.integrity_audit import (
    AuditEvent, AuditEventType, IntegrityAuditLedger, ReviewDisposition,
    build_integrity_audit_ledger,
)

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def event(event_id="event-1", **kwargs):
    values = {
        "event_id": event_id,
        "event_type": AuditEventType.CROSS_SOURCE_ANOMALY,
        "occurred_at_utc": NOW,
        "source_id": "provider-a",
        "retrieval_ids": ("retrieval-a", "retrieval-b"),
        "incident_ids": ("incident-1",),
        "fixture_ids": ("fixture-1",),
        "reconciliation_ref": "reconciliation:sha256:abc",
        "anomaly_fingerprint": "sha256:def",
        "evidence_refs": ("evidence:case-1",),
    }
    values.update(kwargs)
    return AuditEvent(**values)


def test_append_creates_new_ledger_and_preserves_prior_snapshot():
    first = IntegrityAuditLedger().append(event())
    second = first.append(event("event-2", event_type=AuditEventType.REVIEW_DISPOSITION,
                                disposition=ReviewDisposition.CONFIRMED,
                                reviewer_ref="reviewer:1"))
    assert len(first.entries) == 1
    assert len(second.entries) == 2
    assert second.entries[0] == first.entries[0]
    assert second.entries[1].previous_hash == first.head_hash
    assert second.verify()


def test_chain_is_deterministic_for_same_ordered_events():
    events = (event(), event("event-2"))
    assert build_integrity_audit_ledger(events).head_hash == build_integrity_audit_ledger(events).head_hash


def test_duplicate_event_ids_are_rejected():
    with pytest.raises(ValueError, match="duplicate event_id"):
        build_integrity_audit_ledger((event(), event()))


def test_reviewed_disposition_requires_reviewer():
    with pytest.raises(ValueError, match="reviewer_ref"):
        event(disposition=ReviewDisposition.CONFIRMED)


def test_unreviewed_event_does_not_require_reviewer():
    assert event().reviewer_ref is None


def test_timezone_and_reference_validation():
    with pytest.raises(ValueError, match="timezone-aware"):
        event(occurred_at_utc=datetime(2026, 12, 18, 12))
    with pytest.raises(ValueError, match="cannot contain duplicates"):
        event(retrieval_ids=("same", "same"))


def test_tampered_entry_fails_verification():
    ledger = IntegrityAuditLedger().append(event())
    original = ledger.entries[0]
    tampered = replace(original, entry_hash="sha256:tampered")
    object.__setattr__(ledger, "entries", (tampered,))
    assert ledger.verify() is False


def test_export_marks_durability_boundary():
    exported = IntegrityAuditLedger().append(event()).to_dict()
    assert exported["schema_version"] == 1
    assert exported["append_only"] is True
    assert exported["durable_storage_provided"] is False
    assert exported["entry_count"] == 1

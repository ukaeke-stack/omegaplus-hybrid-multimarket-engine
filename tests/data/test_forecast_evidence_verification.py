from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.data.forecast_evidence_verification import (
    verify_forecast_evidence,
)
from omegaplus_engine.data.forecast_traceability import (
    ForecastAuditTrace,
    SQLiteForecastAuditTraceStore,
)
from omegaplus_engine.data.integrity_audit import AuditEvent, AuditEventType
from omegaplus_engine.data.sqlite_integrity_audit import SQLiteIntegrityAuditStore

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def stores(path):
    audit = SQLiteIntegrityAuditStore(path)
    trace = SQLiteForecastAuditTraceStore(path)
    return audit, trace


def seed_event(audit):
    audit.append(AuditEvent(
        event_id="audit-1",
        event_type=AuditEventType.CROSS_SOURCE_ANOMALY,
        occurred_at_utc=NOW,
        source_id="provider-a",
        fixture_ids=("fixture-1",),
        anomaly_fingerprint="sha256:anomaly",
    ))


def seed_trace(trace):
    trace.append(ForecastAuditTrace(
        trace_id="trace-1",
        forecast_id="forecast-1",
        audit_event_id="audit-1",
        recorded_at_utc=NOW,
        evidence_refs=("evaluation:run-1",),
    ))


def test_verifies_both_chains_and_cross_reference(tmp_path):
    audit, trace = stores(tmp_path / "engine.sqlite")
    seed_event(audit)
    seed_trace(trace)

    result = verify_forecast_evidence(audit, trace)

    assert result.verified is True
    assert result.audit_event_count == 1
    assert result.trace_count == 1
    assert result.unresolved_audit_event_ids == ()


def test_missing_cross_store_reference_fails_closed(tmp_path):
    path = tmp_path / "engine.sqlite"
    audit, trace = stores(path)
    seed_event(audit)
    seed_trace(trace)

    # Simulate out-of-band database tampering that bypasses SQLite guards.
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER integrity_audit_no_delete")
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute("DELETE FROM integrity_audit_entries WHERE event_id='audit-1'")

    result = verify_forecast_evidence(audit, trace)

    assert result.verified is False
    assert result.audit_event_count == 0
    assert result.trace_count == 1
    assert result.unresolved_audit_event_ids == ("audit-1",)


def test_different_databases_are_rejected(tmp_path):
    audit, _ = stores(tmp_path / "audit.sqlite")
    _, trace = stores(tmp_path / "trace.sqlite")

    with pytest.raises(ValueError, match="same database"):
        verify_forecast_evidence(audit, trace)


def test_invalid_store_types_are_rejected():
    with pytest.raises(TypeError, match="audit_store"):
        verify_forecast_evidence(object(), object())


def test_audit_chain_tampering_propagates_as_failure(tmp_path):
    path = tmp_path / "engine.sqlite"
    audit, trace = stores(path)
    seed_event(audit)
    seed_trace(trace)

    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER integrity_audit_no_update")
        connection.execute(
            "UPDATE integrity_audit_entries SET event_json=? WHERE event_id='audit-1'",
            ('{"event_id":"forged"}',),
        )

    with pytest.raises((ValueError, KeyError, TypeError)):
        verify_forecast_evidence(audit, trace)

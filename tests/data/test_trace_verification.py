from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.data.forecast_traceability import (
    ForecastAuditTrace, SQLiteForecastAuditTraceStore,
)
from omegaplus_engine.data.integrity_audit import AuditEvent, AuditEventType
from omegaplus_engine.data.sqlite_integrity_audit import SQLiteIntegrityAuditStore
from omegaplus_engine.data.trace_verification import verify_forecast_traceability

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def setup_stores(path):
    audit = SQLiteIntegrityAuditStore(path)
    audit.append(AuditEvent(
        event_id="audit-1",
        event_type=AuditEventType.CROSS_SOURCE_ANOMALY,
        occurred_at_utc=NOW,
        source_id="provider-a",
        fixture_ids=("fixture-1",),
        anomaly_fingerprint="sha256:anomaly",
    ))
    traces = SQLiteForecastAuditTraceStore(path)
    traces.append(ForecastAuditTrace(
        trace_id="trace-1",
        forecast_id="forecast-1",
        audit_event_id="audit-1",
        recorded_at_utc=NOW,
        evidence_refs=("evaluation:run-1", "manifest:hash-1"),
    ))
    return traces, audit


def test_verifies_cross_store_references(tmp_path):
    traces, audit = setup_stores(tmp_path / "ledger.sqlite")
    report = verify_forecast_traceability(traces, audit)
    assert report.verified is True
    assert report.trace_count == 1
    assert report.forecast_count == 1
    assert report.audit_event_count == 1
    assert report.issues == ()


def test_detects_missing_cross_store_reference_after_external_tampering(tmp_path):
    path = tmp_path / "ledger.sqlite"
    traces, audit = setup_stores(path)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER integrity_audit_no_delete")
        connection.execute("DELETE FROM integrity_audit_entries WHERE event_id='audit-1'")
    report = verify_forecast_traceability(traces, audit)
    assert report.verified is False
    assert report.issues[0].code == "missing_integrity_audit_event"
    assert report.issues[0].trace_id == "trace-1"


def test_invalid_trace_chain_fails_closed(tmp_path):
    path = tmp_path / "ledger.sqlite"
    traces, audit = setup_stores(path)
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER forecast_audit_traces_no_update")
        connection.execute("UPDATE forecast_audit_traces SET trace_hash='forged' WHERE sequence=1")
    report = verify_forecast_traceability(traces, audit)
    assert report.verified is False
    assert report.issues[0].code.startswith("trace_store_invalid:")


def test_rejects_wrong_store_types(tmp_path):
    traces, audit = setup_stores(tmp_path / "ledger.sqlite")
    with pytest.raises(TypeError):
        verify_forecast_traceability(object(), audit)
    with pytest.raises(TypeError):
        verify_forecast_traceability(traces, object())

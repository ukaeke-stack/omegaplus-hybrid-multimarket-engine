from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.data.integrity_audit import AuditEvent, AuditEventType
from omegaplus_engine.data.sqlite_integrity_audit import SQLiteIntegrityAuditStore
from omegaplus_engine.data.forecast_traceability import (
    ForecastAuditTrace, SQLiteForecastAuditTraceStore,
)

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def seed_audit(path):
    store = SQLiteIntegrityAuditStore(path)
    store.append(AuditEvent(
        event_id="integrity-event-1",
        event_type=AuditEventType.CROSS_SOURCE_ANOMALY,
        occurred_at_utc=NOW,
        source_id="provider-a",
        fixture_ids=("fixture-1",),
        anomaly_fingerprint="sha256:anomaly",
    ))


def trace(trace_id="trace-1", **overrides):
    values = {
        "trace_id": trace_id,
        "forecast_id": "forecast-2026-001",
        "audit_event_id": "integrity-event-1",
        "recorded_at_utc": NOW,
        "evidence_refs": ("evaluation:run-42", "manifest:abc"),
    }
    values.update(overrides)
    return ForecastAuditTrace(**values)


def test_trace_requires_existing_integrity_event_and_persists(tmp_path):
    path = tmp_path / "engine.sqlite"
    seed_audit(path)
    store = SQLiteForecastAuditTraceStore(path)
    result = store.append(trace())
    assert len(result) == 1
    assert result[0].trace == trace()
    assert store.load() == result


def test_missing_audit_event_fails_closed(tmp_path):
    path = tmp_path / "engine.sqlite"
    SQLiteIntegrityAuditStore(path)
    store = SQLiteForecastAuditTraceStore(path)
    with pytest.raises(ValueError, match="existing integrity audit event"):
        store.append(trace())


def test_duplicate_trace_id_is_rejected(tmp_path):
    path = tmp_path / "engine.sqlite"
    seed_audit(path)
    store = SQLiteForecastAuditTraceStore(path)
    store.append(trace())
    with pytest.raises(ValueError, match="duplicate trace_id"):
        store.append(trace())


def test_trace_chain_is_append_only(tmp_path):
    path = tmp_path / "engine.sqlite"
    seed_audit(path)
    store = SQLiteForecastAuditTraceStore(path)
    store.append(trace())
    with sqlite3.connect(path) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM forecast_audit_traces WHERE sequence=1")


def test_tampered_trace_is_detected(tmp_path):
    path = tmp_path / "engine.sqlite"
    seed_audit(path)
    store = SQLiteForecastAuditTraceStore(path)
    store.append(trace())
    with sqlite3.connect(path) as connection:
        connection.execute("DROP TRIGGER forecast_audit_traces_no_update")
        connection.execute(
            "UPDATE forecast_audit_traces SET trace_json=? WHERE sequence=1",
            ('{"trace_id":"forged"}',),
        )
    with pytest.raises((ValueError, KeyError, TypeError)):
        store.load()


def test_multiple_traces_form_verified_chain(tmp_path):
    path = tmp_path / "engine.sqlite"
    seed_audit(path)
    store = SQLiteForecastAuditTraceStore(path)
    first = store.append(trace())
    second = store.append(trace("trace-2", forecast_id="forecast-2026-002"))
    assert len(first) == 1
    assert len(second) == 2
    assert second[1].previous_hash == second[0].trace_hash
    assert store.load() == second

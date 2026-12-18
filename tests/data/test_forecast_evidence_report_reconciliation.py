import json
from datetime import datetime, timezone

from omegaplus_engine.data.forecast_evidence_report import build_forecast_evidence_report
from omegaplus_engine.data.forecast_evidence_report_reconciliation import (
    reconcile_forecast_evidence_report,
)
from omegaplus_engine.data.forecast_traceability import (
    ForecastAuditTrace,
    SQLiteForecastAuditTraceStore,
)
from omegaplus_engine.data.integrity_audit import AuditEvent, AuditEventType
from omegaplus_engine.data.sqlite_integrity_audit import SQLiteIntegrityAuditStore

NOW = datetime(2026, 12, 18, 13, tzinfo=timezone.utc)


def stores(path):
    return SQLiteIntegrityAuditStore(path), SQLiteForecastAuditTraceStore(path)


def add_evidence(audit, trace, suffix):
    audit.append(AuditEvent(
        event_id=f"audit-{suffix}",
        event_type=AuditEventType.CROSS_SOURCE_ANOMALY,
        occurred_at_utc=NOW,
        source_id="provider-a",
        fixture_ids=(f"fixture-{suffix}",),
        anomaly_fingerprint=f"sha256:{suffix}",
    ))
    trace.append(ForecastAuditTrace(
        trace_id=f"trace-{suffix}",
        forecast_id=f"forecast-{suffix}",
        audit_event_id=f"audit-{suffix}",
        recorded_at_utc=NOW,
    ))


def test_current_export_reconciles(tmp_path):
    audit, trace = stores(tmp_path / "current.sqlite")
    add_evidence(audit, trace, "1")
    report = build_forecast_evidence_report(audit, trace)

    result = reconcile_forecast_evidence_report(report.to_json(), audit, trace)

    assert result.report_valid is True
    assert result.matches_current_state is True
    assert result.errors == ()


def test_valid_but_stale_report_is_not_current(tmp_path):
    audit, trace = stores(tmp_path / "stale.sqlite")
    add_evidence(audit, trace, "1")
    old_report = build_forecast_evidence_report(audit, trace)
    add_evidence(audit, trace, "2")

    result = reconcile_forecast_evidence_report(old_report.to_json(), audit, trace)

    assert result.report_valid is True
    assert result.matches_current_state is False
    assert result.errors == ("report does not match the current verified store snapshot",)


def test_tampered_report_is_rejected_before_store_comparison(tmp_path):
    audit, trace = stores(tmp_path / "tampered.sqlite")
    report = build_forecast_evidence_report(audit, trace)
    data = json.loads(report.to_json())
    data["trace_count"] = 1

    result = reconcile_forecast_evidence_report(json.dumps(data), audit, trace)

    assert result.report_valid is False
    assert result.matches_current_state is False
    assert "report digest mismatch" in result.errors


def test_corrupt_store_fails_closed(tmp_path):
    audit, trace = stores(tmp_path / "corrupt.sqlite")
    report = build_forecast_evidence_report(audit, trace)
    # Insert a malformed row outside the store API to simulate storage damage.
    import sqlite3
    with sqlite3.connect(audit.database_path) as connection:
        connection.execute(
            "INSERT INTO integrity_audit_entries "
            "(sequence,event_id,event_json,previous_hash,entry_hash) "
            "VALUES (1,'broken','{}','genesis','sha256:" + "0" * 64 + "')"
        )

    result = reconcile_forecast_evidence_report(report.to_json(), audit, trace)

    assert result.report_valid is True
    assert result.matches_current_state is False
    assert result.errors[0].startswith("current_store_verification_failed:")

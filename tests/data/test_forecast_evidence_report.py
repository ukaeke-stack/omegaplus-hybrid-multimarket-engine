import json
from datetime import datetime, timezone

from omegaplus_engine.data.forecast_evidence_report import (
    build_forecast_evidence_report,
)
from omegaplus_engine.data.forecast_traceability import (
    ForecastAuditTrace,
    SQLiteForecastAuditTraceStore,
)
from omegaplus_engine.data.integrity_audit import AuditEvent, AuditEventType
from omegaplus_engine.data.sqlite_integrity_audit import SQLiteIntegrityAuditStore

NOW = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)


def seeded_stores(path):
    audit = SQLiteIntegrityAuditStore(path)
    trace = SQLiteForecastAuditTraceStore(path)
    audit.append(AuditEvent(
        event_id="audit-1",
        event_type=AuditEventType.CROSS_SOURCE_ANOMALY,
        occurred_at_utc=NOW,
        source_id="provider-a",
        fixture_ids=("fixture-1",),
        anomaly_fingerprint="sha256:anomaly",
    ))
    trace.append(ForecastAuditTrace(
        trace_id="trace-1",
        forecast_id="forecast-1",
        audit_event_id="audit-1",
        recorded_at_utc=NOW,
        evidence_refs=("evaluation:run-1",),
    ))
    return audit, trace


def test_report_contains_verified_chain_heads_and_counts(tmp_path):
    audit, trace = seeded_stores(tmp_path / "engine.sqlite")

    report = build_forecast_evidence_report(audit, trace)
    exported = json.loads(report.to_json())

    assert report.verified is True
    assert report.audit_event_count == 1
    assert report.trace_count == 1
    assert report.audit_head_hash.startswith("sha256:")
    assert report.trace_head_hash.startswith("sha256:")
    assert exported["report_sha256"] == report.report_sha256
    assert exported["verified"] is True


def test_report_is_deterministic_for_unchanged_stores(tmp_path):
    audit, trace = seeded_stores(tmp_path / "engine.sqlite")

    first = build_forecast_evidence_report(audit, trace)
    second = build_forecast_evidence_report(audit, trace)

    assert first.to_json() == second.to_json()
    assert first.report_sha256 == second.report_sha256


def test_empty_stores_produce_genesis_heads_and_valid_report(tmp_path):
    path = tmp_path / "empty.sqlite"
    audit = SQLiteIntegrityAuditStore(path)
    trace = SQLiteForecastAuditTraceStore(path)

    report = build_forecast_evidence_report(audit, trace)

    assert report.verified is True
    assert report.audit_head_hash == "genesis"
    assert report.trace_head_hash == "genesis"
    assert report.audit_event_count == 0
    assert report.trace_count == 0

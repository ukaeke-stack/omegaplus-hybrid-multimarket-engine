import json

from omegaplus_engine.data.forecast_evidence_report import build_forecast_evidence_report
from omegaplus_engine.data.forecast_evidence_report_validation import (
    validate_forecast_evidence_report,
)
from omegaplus_engine.data.forecast_traceability import SQLiteForecastAuditTraceStore
from omegaplus_engine.data.sqlite_integrity_audit import SQLiteIntegrityAuditStore


def test_valid_export_passes_validation(tmp_path):
    path = tmp_path / "empty.sqlite"
    report = build_forecast_evidence_report(
        SQLiteIntegrityAuditStore(path), SQLiteForecastAuditTraceStore(path)
    )
    result = validate_forecast_evidence_report(report.to_json())
    assert result.valid is True
    assert result.errors == ()


def test_modified_report_field_fails_digest_validation(tmp_path):
    path = tmp_path / "empty.sqlite"
    report = build_forecast_evidence_report(
        SQLiteIntegrityAuditStore(path), SQLiteForecastAuditTraceStore(path)
    )
    data = json.loads(report.to_json())
    data["audit_event_count"] = 9
    result = validate_forecast_evidence_report(json.dumps(data))
    assert result.valid is False
    assert "report digest mismatch" in result.errors


def test_duplicate_json_keys_are_rejected():
    result = validate_forecast_evidence_report('{"schema_version":1,"schema_version":1}')
    assert result.valid is False
    assert result.errors[0].startswith("invalid_json: duplicate JSON key")


def test_unexpected_fields_are_rejected(tmp_path):
    path = tmp_path / "empty.sqlite"
    report = build_forecast_evidence_report(
        SQLiteIntegrityAuditStore(path), SQLiteForecastAuditTraceStore(path)
    )
    data = json.loads(report.to_json())
    data["trusted"] = True
    result = validate_forecast_evidence_report(json.dumps(data))
    assert result.valid is False
    assert any(error.startswith("unexpected_fields:") for error in result.errors)


def test_boolean_is_not_accepted_as_integer_count(tmp_path):
    path = tmp_path / "empty.sqlite"
    report = build_forecast_evidence_report(
        SQLiteIntegrityAuditStore(path), SQLiteForecastAuditTraceStore(path)
    )
    data = json.loads(report.to_json())
    data["audit_event_count"] = True
    result = validate_forecast_evidence_report(json.dumps(data))
    assert result.valid is False
    assert "audit_event_count must be a non-negative integer" in result.errors


def test_non_finite_json_constant_is_rejected():
    result = validate_forecast_evidence_report('{"value":NaN}')
    assert result.valid is False
    assert result.errors[0].startswith("invalid_json:")

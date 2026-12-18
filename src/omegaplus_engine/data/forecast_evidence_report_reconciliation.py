"""Compare an exported evidence report with the current verified stores."""
from __future__ import annotations

from dataclasses import dataclass

from .forecast_evidence_report import build_forecast_evidence_report
from .forecast_evidence_report_validation import validate_forecast_evidence_report
from .forecast_traceability import SQLiteForecastAuditTraceStore
from .sqlite_integrity_audit import SQLiteIntegrityAuditStore


@dataclass(frozen=True, slots=True)
class ForecastEvidenceReportReconciliation:
    report_valid: bool
    matches_current_state: bool
    errors: tuple[str, ...]


def reconcile_forecast_evidence_report(
    report_json: str,
    audit_store: SQLiteIntegrityAuditStore,
    trace_store: SQLiteForecastAuditTraceStore,
) -> ForecastEvidenceReportReconciliation:
    """Validate an export and compare it to a fresh, internally verified snapshot.

    A valid report can be stale if either store has advanced since export.
    Store corruption or read errors fail closed and are surfaced as errors.
    """
    validation = validate_forecast_evidence_report(report_json)
    if not validation.valid:
        return ForecastEvidenceReportReconciliation(
            report_valid=False,
            matches_current_state=False,
            errors=validation.errors,
        )
    try:
        current = build_forecast_evidence_report(audit_store, trace_store)
    except Exception as exc:
        return ForecastEvidenceReportReconciliation(
            report_valid=True,
            matches_current_state=False,
            errors=(f"current_store_verification_failed: {type(exc).__name__}: {exc}",),
        )

    import json

    try:
        exported = json.loads(report_json)
    except (json.JSONDecodeError, TypeError) as exc:
        # Defensive: validation has already parsed the same input.
        return ForecastEvidenceReportReconciliation(False, False, (f"invalid_json: {exc}",))

    current_payload = {**current.payload(), "report_sha256": current.report_sha256}
    if exported != current_payload:
        return ForecastEvidenceReportReconciliation(
            report_valid=True,
            matches_current_state=False,
            errors=("report does not match the current verified store snapshot",),
        )
    return ForecastEvidenceReportReconciliation(True, True, ())

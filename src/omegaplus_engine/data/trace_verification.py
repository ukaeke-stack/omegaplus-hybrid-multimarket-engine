"""Read-only verification across durable forecast traces and integrity audit.

This layer checks that every persisted forecast trace still resolves to an
integrity audit event. It does not infer forecast correctness or promote models.
"""
from __future__ import annotations

from dataclasses import dataclass

from .forecast_traceability import SQLiteForecastAuditTraceStore
from .sqlite_integrity_audit import SQLiteIntegrityAuditStore


@dataclass(frozen=True, slots=True)
class TraceVerificationIssue:
    code: str
    trace_id: str | None = None


@dataclass(frozen=True, slots=True)
class TraceVerificationReport:
    verified: bool
    trace_count: int
    forecast_count: int
    audit_event_count: int
    issues: tuple[TraceVerificationIssue, ...]


def verify_forecast_traceability(
    trace_store: SQLiteForecastAuditTraceStore,
    audit_store: SQLiteIntegrityAuditStore,
) -> TraceVerificationReport:
    """Verify both hash chains and all cross-store event references.

    A malformed or unavailable store produces a failed report. Error messages
    are intentionally not copied into the report because they may contain
    paths or operational details; the exception class is represented by a
    stable issue code.
    """
    if not isinstance(trace_store, SQLiteForecastAuditTraceStore):
        raise TypeError("trace_store must be SQLiteForecastAuditTraceStore")
    if not isinstance(audit_store, SQLiteIntegrityAuditStore):
        raise TypeError("audit_store must be SQLiteIntegrityAuditStore")

    try:
        traces = trace_store.load()
    except Exception as exc:
        return TraceVerificationReport(
            verified=False, trace_count=0, forecast_count=0,
            audit_event_count=0,
            issues=(TraceVerificationIssue(f"trace_store_invalid:{type(exc).__name__}"),),
        )

    try:
        audit_ledger = audit_store.load()
    except Exception as exc:
        return TraceVerificationReport(
            verified=False, trace_count=len(traces),
            forecast_count=len({entry.trace.forecast_id for entry in traces}),
            audit_event_count=0,
            issues=(TraceVerificationIssue(f"audit_store_invalid:{type(exc).__name__}"),),
        )

    audit_ids = {entry.event.event_id for entry in audit_ledger.entries}
    issues = tuple(
        TraceVerificationIssue("missing_integrity_audit_event", entry.trace.trace_id)
        for entry in traces
        if entry.trace.audit_event_id not in audit_ids
    )
    return TraceVerificationReport(
        verified=not issues,
        trace_count=len(traces),
        forecast_count=len({entry.trace.forecast_id for entry in traces}),
        audit_event_count=len(audit_ledger.entries),
        issues=issues,
    )

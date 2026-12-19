"""Cross-store verification of forecast trace links and integrity audit history.

This verifies internal consistency and referential integrity only. It does not
validate forecast quality, evidence authenticity, or model promotion eligibility.
"""
from __future__ import annotations

from dataclasses import dataclass

from .forecast_traceability import SQLiteForecastAuditTraceStore
from .sqlite_integrity_audit import SQLiteIntegrityAuditStore


@dataclass(frozen=True, slots=True)
class ForecastEvidenceVerification:
    """Immutable result of a complete forecast-evidence consistency check."""

    verified: bool
    audit_event_count: int
    trace_count: int
    unresolved_audit_event_ids: tuple[str, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.verified, bool):
            raise TypeError("verified must be bool")
        for name in ("audit_event_count", "trace_count"):
            value = getattr(self, name)
            if not isinstance(value, int) or isinstance(value, bool) or value < 0:
                raise ValueError(f"{name} must be a non-negative integer")
        if not isinstance(self.unresolved_audit_event_ids, tuple):
            raise TypeError("unresolved_audit_event_ids must be a tuple")
        if any(not isinstance(value, str) or not value.strip()
               for value in self.unresolved_audit_event_ids):
            raise ValueError("unresolved audit event IDs must be non-empty strings")
        if len(self.unresolved_audit_event_ids) != len(set(self.unresolved_audit_event_ids)):
            raise ValueError("unresolved audit event IDs cannot contain duplicates")
        if self.verified != (not self.unresolved_audit_event_ids):
            raise ValueError("verified must reflect unresolved audit references")


def verify_forecast_evidence(
    audit_store: SQLiteIntegrityAuditStore,
    trace_store: SQLiteForecastAuditTraceStore,
) -> ForecastEvidenceVerification:
    """Verify both hash chains and every trace-to-audit-event reference.

    The stores must address the same database. Each store independently
    verifies its own chain during load; this function then verifies the
    cross-store references. Any malformed chain or storage error propagates
    rather than being converted into a successful or partial verification.
    """
    if not isinstance(audit_store, SQLiteIntegrityAuditStore):
        raise TypeError("audit_store must be SQLiteIntegrityAuditStore")
    if not isinstance(trace_store, SQLiteForecastAuditTraceStore):
        raise TypeError("trace_store must be SQLiteForecastAuditTraceStore")
    if audit_store.database_path != trace_store.database_path:
        raise ValueError("audit_store and trace_store must use the same database")

    ledger = audit_store.load()
    traces = trace_store.load()
    if not ledger.verify():
        raise ValueError("integrity audit ledger verification failed")

    audit_event_ids = {entry.event.event_id for entry in ledger.entries}
    unresolved = tuple(sorted({
        entry.trace.audit_event_id
        for entry in traces
        if entry.trace.audit_event_id not in audit_event_ids
    }))
    return ForecastEvidenceVerification(
        verified=not unresolved,
        audit_event_count=len(ledger.entries),
        trace_count=len(traces),
        unresolved_audit_event_ids=unresolved,
    )

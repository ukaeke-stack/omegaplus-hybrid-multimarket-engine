"""Deterministic exportable reports for forecast-evidence verification."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json

from .forecast_evidence_verification import verify_forecast_evidence
from .forecast_traceability import SQLiteForecastAuditTraceStore
from .sqlite_integrity_audit import SQLiteIntegrityAuditStore


@dataclass(frozen=True, slots=True)
class ForecastEvidenceReport:
    """A deterministic verification snapshot with an integrity digest."""

    schema_version: int
    verified: bool
    audit_event_count: int
    trace_count: int
    audit_head_hash: str
    trace_head_hash: str
    unresolved_audit_event_ids: tuple[str, ...]
    report_sha256: str

    def payload(self) -> dict:
        """Return the canonical report fields, excluding the report digest."""
        return {
            "schema_version": self.schema_version,
            "verified": self.verified,
            "audit_event_count": self.audit_event_count,
            "trace_count": self.trace_count,
            "audit_head_hash": self.audit_head_hash,
            "trace_head_hash": self.trace_head_hash,
            "unresolved_audit_event_ids": list(self.unresolved_audit_event_ids),
        }

    def to_json(self) -> str:
        """Serialize the report using stable key ordering and compact JSON."""
        return json.dumps(
            {**self.payload(), "report_sha256": self.report_sha256},
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )


def build_forecast_evidence_report(
    audit_store: SQLiteIntegrityAuditStore,
    trace_store: SQLiteForecastAuditTraceStore,
) -> ForecastEvidenceReport:
    """Build a deterministic report; fail if either store changes mid-snapshot.

    The underlying stores verify their complete hash chains. Counts are checked
    again after loading heads to detect concurrent appends between verification
    and snapshot construction. This is not a signed or externally anchored
    checkpoint.
    """
    verification = verify_forecast_evidence(audit_store, trace_store)
    ledger = audit_store.load()
    traces = trace_store.load()
    if len(ledger.entries) != verification.audit_event_count:
        raise RuntimeError("audit ledger changed during report construction")
    if len(traces) != verification.trace_count:
        raise RuntimeError("forecast trace store changed during report construction")

    payload = {
        "schema_version": 1,
        "verified": verification.verified,
        "audit_event_count": len(ledger.entries),
        "trace_count": len(traces),
        "audit_head_hash": ledger.head_hash,
        "trace_head_hash": traces[-1].trace_hash if traces else "genesis",
        "unresolved_audit_event_ids": list(verification.unresolved_audit_event_ids),
    }
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    digest = "sha256:" + hashlib.sha256(encoded).hexdigest()
    return ForecastEvidenceReport(
        schema_version=1,
        verified=verification.verified,
        audit_event_count=len(ledger.entries),
        trace_count=len(traces),
        audit_head_hash=ledger.head_hash,
        trace_head_hash=traces[-1].trace_hash if traces else "genesis",
        unresolved_audit_event_ids=verification.unresolved_audit_event_ids,
        report_sha256=digest,
    )

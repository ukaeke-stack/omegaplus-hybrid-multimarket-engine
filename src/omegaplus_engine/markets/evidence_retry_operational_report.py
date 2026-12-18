"""Read-only operational report combining retry health and alert evaluation."""
from __future__ import annotations

from datetime import datetime

from .evidence_retry_alerts import (
    EvidenceRetryAlertThresholds,
    evaluate_evidence_retry_alerts,
)


def build_evidence_retry_operational_report(
    registry,
    *,
    now_utc: datetime,
    max_attempts: int = 5,
    evidence_max_age_days: int = 30,
    thresholds: EvidenceRetryAlertThresholds | None = None,
) -> dict:
    """Build a deterministic, read-only queue report; never dispatches or mutates."""
    health_reader = getattr(registry, "evidence_retry_queue_health", None)
    if not callable(health_reader):
        raise TypeError("registry must expose evidence_retry_queue_health")
    snapshot = health_reader(
        now_utc=now_utc,
        max_attempts=max_attempts,
        evidence_max_age_days=evidence_max_age_days,
    )
    alerts = evaluate_evidence_retry_alerts(
        snapshot, now_utc=now_utc, thresholds=thresholds
    )
    return {
        "generated_at_utc": alerts["evaluated_at_utc"],
        "queue_health": snapshot,
        "alerts": alerts,
        "status": (
            "critical" if alerts["counts"]["critical"]
            else "warning" if alerts["counts"]["warning"]
            else "healthy"
        ),
    }

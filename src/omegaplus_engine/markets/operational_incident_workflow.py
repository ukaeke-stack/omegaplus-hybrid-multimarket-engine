"""Coordinated operational incident workflow for evidence retry alerts."""
from __future__ import annotations

from datetime import datetime

from .alert_escalation import AlertEscalationPolicy, evaluate_alert_escalation
from .evidence_retry_alert_ledger import EvidenceRetryAlertLedger
from .evidence_retry_alerts import (
    EvidenceRetryAlertThresholds,
    evaluate_evidence_retry_alerts,
)


class OperationalIncidentWorkflow:
    """Connect detection, durable alert lifecycle, escalation, and human recovery review.

    Detection and escalation are automated and deterministic. Recovery assessment
    is explicitly human-authored; this coordinator never closes an incident based
    on a review decision alone.
    """

    def __init__(self, ledger: EvidenceRetryAlertLedger) -> None:
        if not isinstance(ledger, EvidenceRetryAlertLedger):
            raise TypeError("ledger must be an EvidenceRetryAlertLedger")
        self.ledger = ledger

    def evaluate(
        self,
        snapshot: dict,
        *,
        now_utc: datetime,
        alert_thresholds: EvidenceRetryAlertThresholds | None = None,
        escalation_policy: AlertEscalationPolicy | None = None,
    ) -> dict:
        """Persist detection transitions, then calculate escalation for active incidents."""
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("generated_at_utc"), str):
            raise ValueError("snapshot must include generated_at_utc")
        try:
            snapshot_generated_at = datetime.fromisoformat(
                snapshot["generated_at_utc"].replace("Z", "+00:00")
            )
        except ValueError as exc:
            raise ValueError("snapshot generated_at_utc must be a valid ISO-8601 timestamp") from exc
        if snapshot_generated_at.tzinfo is None or snapshot_generated_at.utcoffset() is None:
            raise ValueError("snapshot generated_at_utc must be timezone-aware")
        detection = evaluate_evidence_retry_alerts(
            snapshot, now_utc=now_utc, thresholds=alert_thresholds
        )
        lifecycle = self.ledger.record_evaluation(
            detection, recorded_at_utc=now_utc,
            snapshot_generated_at_utc=snapshot_generated_at,
        )
        escalation = evaluate_alert_escalation(
            self.ledger.active_alerts(), now_utc=now_utc, policy=escalation_policy
        )
        return {
            "evaluated_at_utc": detection["evaluated_at_utc"],
            "detection_counts": detection["counts"],
            "lifecycle": lifecycle,
            "escalation": escalation,
            "active_incident_count": len(self.ledger.active_alerts()),
        }

    def review_recovery(
        self,
        alert_key: str,
        *,
        reviewer_id: str,
        decision: str,
        reason: str,
        evidence_reference: str,
        reviewed_at_utc: datetime,
    ) -> int:
        """Record a human assessment; closure still requires a later clean evaluation."""
        return self.ledger.record_recovery_review(
            alert_key, reviewer_id=reviewer_id, decision=decision,
            reason=reason, evidence_reference=evidence_reference,
            reviewed_at_utc=reviewed_at_utc,
        )

"""Deterministic evaluation of persisted safety-control health signals.

This module evaluates snapshots only. It does not send notifications, mutate
eligibility, claim queue work, or infer that a worker is alive between records.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import math


def _threshold(value: float, name: str, *, allow_zero: bool = False) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or not math.isfinite(value) or value < 0 or (not allow_zero and value == 0)):
        qualifier = "non-negative" if allow_zero else "positive"
        raise ValueError(f"{name} must be finite and {qualifier}")
    return float(value)


class SafetyAlertEvaluator:
    """Convert health summaries into stable, machine-readable alert candidates."""

    def __init__(
        self, *, stale_after_seconds: float = 60.0,
        oldest_unresolved_after_seconds: float = 300.0,
        incident_alert_threshold: int = 1,
        dead_letter_alert_threshold: int = 1,
        expired_lease_alert_threshold: int = 1,
    ) -> None:
        self.stale_after_seconds = _threshold(stale_after_seconds, "stale_after_seconds")
        self.oldest_unresolved_after_seconds = _threshold(
            oldest_unresolved_after_seconds, "oldest_unresolved_after_seconds"
        )
        for name, value in (
            ("incident_alert_threshold", incident_alert_threshold),
            ("dead_letter_alert_threshold", dead_letter_alert_threshold),
            ("expired_lease_alert_threshold", expired_lease_alert_threshold),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        self.incident_alert_threshold = incident_alert_threshold
        self.dead_letter_alert_threshold = dead_letter_alert_threshold
        self.expired_lease_alert_threshold = expired_lease_alert_threshold

    @staticmethod
    def _alert(kind: str, subject: str, severity: str, summary: str, details: dict) -> dict:
        identity = {"kind": kind, "subject": subject}
        alert_id = "safety_alert_" + hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()[:24]
        return {
            "alert_id": alert_id, "kind": kind, "subject": subject,
            "severity": severity, "summary": summary, "details": details,
        }

    def evaluate(
        self, *, now: datetime, outbox, incident_journal=None,
    ) -> dict:
        """Evaluate one point-in-time snapshot; never changes source records."""
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        queue = outbox.status_summary(now=now)
        workers = outbox.worker_health_summary(
            now=now, stale_after_seconds=self.stale_after_seconds,
        )
        incidents = incident_journal.list_unresolved() if incident_journal is not None else None
        alerts: list[dict] = []

        if not workers["monitoring_configured"]:
            alerts.append(self._alert(
                "worker_monitoring_unconfigured", "all_workers", "critical",
                "No worker heartbeat has been recorded; worker monitoring is not configured.",
                {"observed_at_utc": workers["observed_at_utc"]},
            ))
        for worker in workers["workers"]:
            if worker["status"] == "degraded":
                alerts.append(self._alert(
                    "worker_degraded", worker["worker_id"], "critical",
                    f"Worker {worker['worker_id']} last reported a degraded state.",
                    worker,
                ))
            elif worker["status"] == "stopped":
                alerts.append(self._alert(
                    "worker_stopped", worker["worker_id"], "warning",
                    f"Worker {worker['worker_id']} last reported stopped.",
                    worker,
                ))
            elif worker["stale"]:
                alerts.append(self._alert(
                    "worker_heartbeat_stale", worker["worker_id"], "critical",
                    f"Worker {worker['worker_id']} heartbeat is stale.",
                    worker,
                ))

        counts = queue["counts"]
        if counts["dead_letter"] >= self.dead_letter_alert_threshold:
            alerts.append(self._alert(
                "dead_letter_operations", "safety_queue", "critical",
                "Safety operations are in the dead-letter queue.",
                {"count": counts["dead_letter"], "threshold": self.dead_letter_alert_threshold},
            ))
        if queue["expired_leases"] >= self.expired_lease_alert_threshold:
            alerts.append(self._alert(
                "expired_safety_leases", "safety_queue", "warning",
                "Safety operation leases have expired.",
                {"count": queue["expired_leases"],
                 "threshold": self.expired_lease_alert_threshold},
            ))
        age = queue["oldest_unresolved_age_seconds"]
        if age is not None and age >= self.oldest_unresolved_after_seconds:
            alerts.append(self._alert(
                "safety_queue_age", "safety_queue", "warning",
                "The oldest unresolved safety operation exceeds its age threshold.",
                {"age_seconds": age,
                 "threshold_seconds": self.oldest_unresolved_after_seconds},
            ))
        if incidents is not None and len(incidents) >= self.incident_alert_threshold:
            alerts.append(self._alert(
                "unresolved_safety_incidents", "incident_journal", "critical",
                "Safety state-change requests remain unconfirmed in the incident journal.",
                {"count": len(incidents),
                 "threshold": self.incident_alert_threshold,
                 "incident_ids": [item["incident_id"] for item in incidents]},
            ))

        alerts.sort(key=lambda item: ({"critical": 0, "warning": 1}.get(item["severity"], 2),
                                      item["kind"], item["subject"]))
        return {
            "observed_at_utc": queue["observed_at_utc"],
            "alert_count": len(alerts),
            "alerts": alerts,
            "queue_health": queue,
            "worker_health": workers,
            "incident_monitoring_configured": incident_journal is not None,
        }

"""Read-only escalation policy for unresolved evidence retry alerts."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone


@dataclass(frozen=True)
class AlertEscalationPolicy:
    acknowledgement_due_seconds: int = 1800
    unresolved_critical_seconds: int = 14400
    acknowledgement_valid_seconds: int = 86400

    def __post_init__(self) -> None:
        values = (self.acknowledgement_due_seconds, self.unresolved_critical_seconds,
                  self.acknowledgement_valid_seconds)
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 1 for v in values):
            raise ValueError("escalation thresholds must be positive integers")
        if self.unresolved_critical_seconds < self.acknowledgement_due_seconds:
            raise ValueError("critical unresolved threshold must be >= acknowledgement due threshold")


def evaluate_alert_escalation(
    active_alerts: tuple | list,
    *,
    now_utc: datetime,
    policy: AlertEscalationPolicy | None = None,
) -> dict:
    """Classify stale acknowledgements and unresolved incidents without mutating records."""
    thresholds = policy or AlertEscalationPolicy()
    now = _aware(now_utc, "now_utc").astimezone(timezone.utc)
    if not isinstance(active_alerts, (tuple, list)):
        raise ValueError("active_alerts must be a sequence")
    results = []
    for alert in active_alerts:
        if not isinstance(alert, dict) or alert.get("state") != "active":
            raise ValueError("only active alert records can be evaluated")
        key = alert.get("alert_key")
        if not isinstance(key, str) or len(key) != 64:
            raise ValueError("alert_key must be a SHA-256 digest")
        opened = _aware(alert.get("recorded_at_utc"), "recorded_at_utc").astimezone(timezone.utc)
        age = max(0, int((now - opened).total_seconds()))
        acknowledgement = alert.get("acknowledgement")
        ack_age = None
        signals = []
        if acknowledgement is None:
            if age >= thresholds.acknowledgement_due_seconds:
                signals.append({"code": "acknowledgement_overdue", "severity": "warning",
                                "age_seconds": age})
        else:
            if not isinstance(acknowledgement, dict):
                raise ValueError("acknowledgement must be a mapping or null")
            ack_at = _aware(acknowledgement.get("acknowledged_at_utc"),
                            "acknowledged_at_utc").astimezone(timezone.utc)
            ack_age = max(0, int((now - ack_at).total_seconds()))
            if ack_age >= thresholds.acknowledgement_valid_seconds:
                signals.append({"code": "acknowledgement_expired", "severity": "warning",
                                "age_seconds": ack_age})
        if age >= thresholds.unresolved_critical_seconds:
            signals.append({"code": "unresolved_incident", "severity": "critical",
                            "age_seconds": age})
        results.append({
            "alert_key": key,
            "provider_id": _bounded(alert.get("provider_id"), "provider_id"),
            "evidence_kind": alert.get("evidence_kind"),
            "alert_code": _bounded(alert.get("code"), "code"),
            "original_severity": alert.get("severity"),
            "age_seconds": age,
            "acknowledgement_age_seconds": ack_age,
            "signals": tuple(signals),
        })
    results.sort(key=lambda item: (
        0 if any(s["severity"] == "critical" for s in item["signals"]) else 1,
        item["alert_key"],
    ))
    critical = sum(s["severity"] == "critical" for item in results for s in item["signals"])
    warning = sum(s["severity"] == "warning" for item in results for s in item["signals"])
    return {
        "evaluated_at_utc": now.isoformat(),
        "policy": {
            "acknowledgement_due_seconds": thresholds.acknowledgement_due_seconds,
            "unresolved_critical_seconds": thresholds.unresolved_critical_seconds,
            "acknowledgement_valid_seconds": thresholds.acknowledgement_valid_seconds,
        },
        "counts": {"critical": critical, "warning": warning, "total": critical + warning},
        "alerts": tuple(results),
    }


def _aware(value: object, field: str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError as exc:
            raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value


def _bounded(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 200:
        raise ValueError(f"{field} is invalid")
    return value

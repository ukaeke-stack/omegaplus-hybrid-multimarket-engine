"""Deterministic operational alert evaluation for evidence retry queue snapshots.

This module evaluates an already-produced WP58 snapshot. It performs no I/O,
does not mutate the registry, and cannot approve providers or dispatch retries.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime


@dataclass(frozen=True)
class EvidenceRetryAlertThresholds:
    """Explicit operational thresholds; durations are measured in seconds."""

    overdue_warning_seconds: int = 900
    overdue_critical_seconds: int = 3600
    repeated_worker_errors_warning: int = 2
    repeated_worker_errors_critical: int = 5

    def __post_init__(self) -> None:
        values = (
            self.overdue_warning_seconds,
            self.overdue_critical_seconds,
            self.repeated_worker_errors_warning,
            self.repeated_worker_errors_critical,
        )
        if any(isinstance(value, bool) or not isinstance(value, int) or value < 1 for value in values):
            raise ValueError("alert thresholds must be positive integers")
        if self.overdue_critical_seconds < self.overdue_warning_seconds:
            raise ValueError("critical overdue threshold must be >= warning threshold")
        if self.repeated_worker_errors_critical < self.repeated_worker_errors_warning:
            raise ValueError("critical worker-error threshold must be >= warning threshold")


def evaluate_evidence_retry_alerts(
    snapshot: dict,
    *,
    now_utc: datetime,
    thresholds: EvidenceRetryAlertThresholds | None = None,
) -> dict:
    """Return stable, redacted alert records derived only from a WP58 snapshot."""
    policy = thresholds or EvidenceRetryAlertThresholds()
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("items"), (tuple, list)):
        raise ValueError("snapshot must contain an items sequence")
    now_text = _utc(now_utc)
    alerts: list[dict] = []

    for item in snapshot["items"]:
        if not isinstance(item, dict):
            raise ValueError("snapshot items must be mappings")
        provider_id = item.get("provider_id")
        evidence_kind = item.get("evidence_kind")
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("snapshot item provider_id is required")
        if evidence_kind not in {"api_documentation", "terms"}:
            raise ValueError("snapshot item evidence_kind is invalid")

        base = {"provider_id": provider_id, "evidence_kind": evidence_kind}
        retry_state = item.get("retry_state")
        retry_at = item.get("retry_eligible_at_utc")
        if retry_state == "scheduled" and retry_at:
            due_at = _parse_utc(retry_at)
            overdue_seconds = max(0, int((datetime.fromisoformat(now_text) - due_at).total_seconds()))
            if overdue_seconds >= policy.overdue_critical_seconds:
                alerts.append({**base, "code": "retry_overdue", "severity": "critical",
                               "observed_seconds": overdue_seconds})
            elif overdue_seconds >= policy.overdue_warning_seconds:
                alerts.append({**base, "code": "retry_overdue", "severity": "warning",
                               "observed_seconds": overdue_seconds})

        if item.get("lease_state") == "expired":
            alerts.append({**base, "code": "lease_expired", "severity": "critical"})

        if retry_state == "blocked":
            alerts.append({**base, "code": "retry_blocked", "severity": "warning",
                           "reason_code": _safe_code(item.get("retry_reason_code"))})

        if item.get("attempts_exhausted") is True:
            alerts.append({**base, "code": "retry_attempts_exhausted", "severity": "critical"})

        evidence_status = item.get("evidence_status")
        if evidence_status in {"changed", "invalid", "invalid_future_timestamp"}:
            alerts.append({**base, "code": "evidence_requires_review", "severity": "critical",
                           "evidence_status": evidence_status})
        elif evidence_status not in {None, "fresh"}:
            alerts.append({**base, "code": "evidence_not_fresh", "severity": "warning",
                           "evidence_status": str(evidence_status)})

        errors = item.get("worker_error_count", 0)
        if isinstance(errors, bool) or not isinstance(errors, int) or errors < 0:
            raise ValueError("worker_error_count must be a non-negative integer")
        if errors >= policy.repeated_worker_errors_critical:
            alerts.append({**base, "code": "repeated_worker_failures", "severity": "critical",
                           "observed_count": errors})
        elif errors >= policy.repeated_worker_errors_warning:
            alerts.append({**base, "code": "repeated_worker_failures", "severity": "warning",
                           "observed_count": errors})

    severity_order = {"critical": 0, "warning": 1}
    alerts.sort(key=lambda alert: (
        severity_order[alert["severity"]], alert["provider_id"],
        alert["evidence_kind"], alert["code"],
    ))
    counts = {
        "critical": sum(alert["severity"] == "critical" for alert in alerts),
        "warning": sum(alert["severity"] == "warning" for alert in alerts),
        "total": len(alerts),
    }
    return {
        "evaluated_at_utc": now_text,
        "source_generated_at_utc": snapshot.get("generated_at_utc"),
        "thresholds": {
            "overdue_warning_seconds": policy.overdue_warning_seconds,
            "overdue_critical_seconds": policy.overdue_critical_seconds,
            "repeated_worker_errors_warning": policy.repeated_worker_errors_warning,
            "repeated_worker_errors_critical": policy.repeated_worker_errors_critical,
        },
        "counts": counts,
        "alerts": tuple(alerts),
    }


def _utc(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must be timezone-aware")
    return value.isoformat()


def _parse_utc(value: str) -> datetime:
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise ValueError("snapshot timestamp must be ISO-8601") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError("snapshot timestamp must be timezone-aware")
    return parsed


def _safe_code(value: object) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    # Reason codes are constrained to a short identifier, never arbitrary error text.
    if len(value) > 80 or not all(char.isalnum() or char in "_-" for char in value):
        return "unclassified"
    return value

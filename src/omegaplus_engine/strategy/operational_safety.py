"""Fail-closed operational gate for forecast publication.

This module evaluates publication eligibility only. It does not deploy models,
place wagers, fetch fixtures, or authenticate the caller; those remain separate
trusted system boundaries.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum


class OperatingMode(str, Enum):
    RESEARCH = "research"
    SHADOW = "shadow"
    APPROVED = "approved"
    SERVING = "serving"
    DISABLED = "disabled"


@dataclass(frozen=True, slots=True)
class PublicationContext:
    mode: OperatingMode
    fixture_status: str
    kickoff_at_utc: datetime
    evaluated_at_utc: datetime
    source_observed_at_utc: datetime
    maximum_source_age: timedelta
    expected_artifact_fingerprint: str
    active_artifact_fingerprint: str
    approved_for_serving: bool
    monitoring_healthy: bool
    dependencies_healthy: bool
    shadow_only: bool = False


@dataclass(frozen=True, slots=True)
class PublicationDecision:
    allowed: bool
    reason_codes: tuple[str, ...]


def _aware_utc(value: datetime, field_name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def evaluate_publication(context: PublicationContext) -> PublicationDecision:
    """Return a deterministic allow/deny decision; unknown states fail closed."""
    if not isinstance(context, PublicationContext):
        raise TypeError("context must be a PublicationContext")

    evaluated = _aware_utc(context.evaluated_at_utc, "evaluated_at_utc")
    kickoff = _aware_utc(context.kickoff_at_utc, "kickoff_at_utc")
    observed = _aware_utc(context.source_observed_at_utc, "source_observed_at_utc")

    reasons: list[str] = []
    if not isinstance(context.mode, OperatingMode):
        reasons.append("OPERATING_MODE_UNKNOWN")
    elif context.mode is not OperatingMode.SERVING:
        reasons.append("OPERATING_MODE_NOT_SERVING")

    if not isinstance(context.fixture_status, str) or context.fixture_status.strip().lower() != "scheduled":
        reasons.append("FIXTURE_NOT_SCHEDULED")
    if evaluated >= kickoff:
        reasons.append("FIXTURE_ALREADY_STARTED")
    if observed > evaluated:
        reasons.append("SOURCE_TIMESTAMP_IN_FUTURE")
    if not isinstance(context.maximum_source_age, timedelta) or context.maximum_source_age <= timedelta(0):
        reasons.append("SOURCE_FRESHNESS_POLICY_INVALID")
    elif evaluated - observed > context.maximum_source_age:
        reasons.append("SOURCE_DATA_STALE")

    expected = context.expected_artifact_fingerprint
    active = context.active_artifact_fingerprint
    if not isinstance(expected, str) or not expected.strip() or expected != active:
        reasons.append("ARTIFACT_FINGERPRINT_MISMATCH")

    if context.approved_for_serving is not True:
        reasons.append("SERVING_APPROVAL_MISSING")
    if context.shadow_only:
        reasons.append("SHADOW_ARTIFACT_CANNOT_PUBLISH")
    if context.monitoring_healthy is not True:
        reasons.append("MONITORING_UNHEALTHY")
    if context.dependencies_healthy is not True:
        reasons.append("DEPENDENCY_UNHEALTHY")

    return PublicationDecision(not reasons, tuple(reasons))


def publish_forecast_if_eligible(
    context: PublicationContext,
    forecast: object,
    publisher,
) -> dict:
    """Invoke the supplied publication callback only after the safety gate passes.

    The caller must supply an already-authenticated, trusted publication
    callback. This function does not provide authentication or durable storage.
    """
    if not callable(publisher):
        raise TypeError("publisher must be callable")
    decision = evaluate_publication(context)
    if not decision.allowed:
        return {
            "status": "publication_blocked",
            "published": False,
            "reason_codes": decision.reason_codes,
        }
    publication_result = publisher(forecast)
    return {
        "status": "publication_submitted",
        "published": True,
        "reason_codes": (),
        "publication_result": publication_result,
    }

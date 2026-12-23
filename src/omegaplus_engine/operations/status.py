"""Validated, provenance-aware status observations for the Sports Data Operations Centre.

This module normalizes observations supplied by authoritative integrations. It does
not perform provider checks, read worker state, or infer that an absent source is
healthy. Callers must supply the actual source, scope and observation timestamp.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Mapping


OPERATIONAL_STATUSES = frozenset({
    "not_configured",
    "not_connected",
    "telemetry_unavailable",
    "unknown",
    "healthy",
    "degraded",
    "failed",
    "disabled",
    "blocked",
})
_TELEMETRY_STATUSES = frozenset({"healthy", "degraded", "failed"})
_MAX_FUTURE_SKEW_SECONDS = 60


def _utc_timestamp(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime):
        raise TypeError(f"{field} must be a datetime")
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class StatusObservation:
    """One scoped operational observation from a named authoritative source."""

    source: str
    scope: Mapping[str, str]
    status: str
    observed_at_utc: datetime
    freshness_seconds: int
    evidence_ref: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.source, str) or not self.source.strip():
            raise ValueError("source must be a non-empty identifier")
        if not isinstance(self.scope, Mapping) or not self.scope:
            raise ValueError("scope must be a non-empty mapping")
        if any(
            not isinstance(key, str) or not key.strip()
            or not isinstance(value, str) or not value.strip()
            for key, value in self.scope.items()
        ):
            raise ValueError("scope keys and values must be non-empty strings")
        if not isinstance(self.status, str) or self.status not in OPERATIONAL_STATUSES:
            raise ValueError("unsupported operational status")
        if (
            isinstance(self.freshness_seconds, bool)
            or not isinstance(self.freshness_seconds, int)
            or self.freshness_seconds <= 0
        ):
            raise ValueError("freshness_seconds must be a positive integer")
        _utc_timestamp(self.observed_at_utc, "observed_at_utc")
        if self.status in _TELEMETRY_STATUSES and (
            not isinstance(self.evidence_ref, str) or not self.evidence_ref.strip()
        ):
            raise ValueError(
                "healthy, degraded and failed observations require evidence_ref"
            )
        if self.evidence_ref is not None and (
            not isinstance(self.evidence_ref, str) or not self.evidence_ref.strip()
        ):
            raise ValueError("evidence_ref must be a non-empty string when supplied")
        # A frozen dataclass does not freeze a caller-owned mapping. Copy and wrap
        # it so later mutations cannot silently change the observation's scope.
        object.__setattr__(self, "scope", MappingProxyType(dict(self.scope)))


def render_status_observation(
    observation: StatusObservation,
    *,
    now_utc: datetime,
) -> dict[str, object]:
    """Return a JSON-safe view with explicit freshness and evidence semantics.

    Telemetry-bearing statuses become stale when their age exceeds the supplied
    freshness policy. Configuration states such as disabled/not_configured are
    not converted to stale because they do not claim current runtime health.
    """
    if not isinstance(observation, StatusObservation):
        raise TypeError("observation must be a StatusObservation")
    now = _utc_timestamp(now_utc, "now_utc")
    observed = _utc_timestamp(observation.observed_at_utc, "observed_at_utc")
    age = (now - observed).total_seconds()
    if age < -_MAX_FUTURE_SKEW_SECONDS:
        raise ValueError("observed_at_utc is too far in the future")
    age_seconds = max(0, int(age))
    telemetry_status = observation.status in _TELEMETRY_STATUSES
    is_stale = telemetry_status and age_seconds > observation.freshness_seconds
    effective_status = "stale" if is_stale else observation.status

    return {
        "source": observation.source,
        "scope": dict(observation.scope),
        "status": effective_status,
        "reported_status": observation.status,
        "observed_at_utc": observed.isoformat().replace("+00:00", "Z"),
        "age_seconds": age_seconds,
        "freshness_seconds": observation.freshness_seconds,
        "freshness_state": (
            "stale" if is_stale
            else "fresh" if telemetry_status
            else "not_applicable"
        ),
        "evidence_ref": observation.evidence_ref,
    }

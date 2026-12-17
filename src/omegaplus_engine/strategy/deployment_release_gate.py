"""Fail-closed deployment gates and rollback decisions.

This module evaluates supplied evidence; it does not deploy artifacts or mutate
production. Evidence must be produced by independent validation/monitoring jobs.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Mapping


@dataclass(frozen=True)
class GatePolicy:
    required_evidence: tuple[str, ...]
    max_evidence_age_seconds: int = 900
    min_holdout_samples: int = 500
    max_brier_score: float = 0.22
    max_calibration_error: float = 0.05
    max_live_error_rate: float = 0.02
    max_consecutive_health_failures: int = 3

    def __post_init__(self) -> None:
        if not self.required_evidence or any(not item for item in self.required_evidence):
            raise ValueError("required_evidence must contain non-empty names")
        if self.max_evidence_age_seconds <= 0 or self.min_holdout_samples <= 0:
            raise ValueError("age and sample thresholds must be positive")
        if not 0 <= self.max_brier_score <= 1:
            raise ValueError("max_brier_score must be in [0, 1]")
        if not 0 <= self.max_calibration_error <= 1:
            raise ValueError("max_calibration_error must be in [0, 1]")
        if not 0 <= self.max_live_error_rate <= 1:
            raise ValueError("max_live_error_rate must be in [0, 1]")
        if self.max_consecutive_health_failures <= 0:
            raise ValueError("health failure threshold must be positive")


@dataclass(frozen=True)
class ReleaseEvidence:
    artifact_digest: str
    market_id: str
    generated_at: datetime
    evidence: Mapping[str, bool]
    holdout_samples: int
    brier_score: float
    calibration_error: float
    live_error_rate: float = 0.0

    def __post_init__(self) -> None:
        if not self.artifact_digest.strip() or not self.market_id.strip():
            raise ValueError("artifact_digest and market_id are required")
        if self.generated_at.tzinfo is None:
            raise ValueError("generated_at must be timezone-aware")


def evaluate_release(
    policy: GatePolicy,
    candidate: ReleaseEvidence,
    *,
    now: datetime | None = None,
) -> dict[str, object]:
    """Return a deterministic decision; missing, stale, or invalid evidence blocks."""
    instant = now or datetime.now(timezone.utc)
    if instant.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    age = (instant - candidate.generated_at).total_seconds()
    failures: list[str] = []
    if age < 0 or age > policy.max_evidence_age_seconds:
        failures.append("evidence_stale_or_future_dated")
    for name in policy.required_evidence:
        if candidate.evidence.get(name) is not True:
            failures.append(f"evidence_missing_or_failed:{name}")
    if candidate.holdout_samples < policy.min_holdout_samples:
        failures.append("holdout_sample_floor_not_met")
    for name, value, maximum in (
        ("brier_score", candidate.brier_score, policy.max_brier_score),
        ("calibration_error", candidate.calibration_error, policy.max_calibration_error),
        ("live_error_rate", candidate.live_error_rate, policy.max_live_error_rate),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
            failures.append(f"invalid_metric:{name}")
        elif value > maximum:
            failures.append(f"metric_threshold_exceeded:{name}")
    return {
        "decision": "eligible_for_separate_deployment_authorization" if not failures else "blocked",
        "market_id": candidate.market_id,
        "artifact_digest": candidate.artifact_digest,
        "failures": failures,
        "evaluated_at": instant.isoformat(),
    }


def should_rollback(
    *,
    consecutive_health_failures: int,
    observed_error_rate: float,
    max_consecutive_health_failures: int = 3,
    max_error_rate: float = 0.02,
) -> dict[str, object]:
    """Return a rollback recommendation without executing a rollback."""
    if isinstance(consecutive_health_failures, bool) or consecutive_health_failures < 0:
        raise ValueError("consecutive_health_failures must be non-negative")
    if max_consecutive_health_failures <= 0:
        raise ValueError("max_consecutive_health_failures must be positive")
    if not 0 <= observed_error_rate <= 1 or not 0 <= max_error_rate <= 1:
        raise ValueError("error rates must be in [0, 1]")
    reasons = []
    if consecutive_health_failures >= max_consecutive_health_failures:
        reasons.append("consecutive_health_failures_threshold_reached")
    if observed_error_rate > max_error_rate:
        reasons.append("live_error_rate_threshold_exceeded")
    return {"decision": "rollback_recommended" if reasons else "continue_monitoring",
            "reasons": reasons}

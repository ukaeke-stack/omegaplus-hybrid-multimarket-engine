"""Evidence-gated market readiness assessment; never grants production approval."""
from __future__ import annotations
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

@dataclass(frozen=True, slots=True)
class MarketReadinessPolicy:
    """Configurable operational floors, not universal statistical guarantees."""
    minimum_validation_observations: int = 100
    minimum_final_test_observations: int = 100
    minimum_rolling_origins: int = 3
    maximum_calibration_error: float = 0.05
    require_bookmaker_advantage: bool = True

    def __post_init__(self) -> None:
        for name in ("minimum_validation_observations", "minimum_final_test_observations", "minimum_rolling_origins"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        value = self.maximum_calibration_error
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= value <= 1:
            raise ValueError("maximum_calibration_error must be a finite value in [0, 1]")

def _count(evidence: Mapping[str, Any], key: str) -> int:
    value = evidence.get(key)
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{key} must be a non-negative integer")
    return value

def _metric(evidence: Mapping[str, Any], key: str) -> float:
    value = evidence.get(key)
    if isinstance(value, bool):
        raise ValueError(f"{key} must be finite")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{key} must be finite") from exc
    if not math.isfinite(result):
        raise ValueError(f"{key} must be finite")
    return result

def assess_market_readiness(market_id: str, evidence: Mapping[str, Any], *, policy: MarketReadinessPolicy = MarketReadinessPolicy()) -> dict[str, Any]:
    """Classify one market from explicit per-market validation evidence.

    Required flags: market_contract_valid, point_in_time_provenance,
    settlement_reconciled, leakage_checks_passed, independent_final_test.
    Required counts: validation_observations, final_test_observations,
    rolling_origins, bookmaker_benchmark_observations.
    Required metrics: final_test_log_loss, final_test_brier_score,
    final_test_calibration_error, model_minus_bookmaker_log_loss,
    model_minus_bookmaker_brier_score.

    Caller flags are assertions, not independently verified facts. A
    shadow_candidate is eligible only for controlled shadow review, never
    automatic production release.
    """
    if not isinstance(market_id, str) or not market_id.strip():
        raise ValueError("market_id must be a non-empty string")
    if not isinstance(evidence, Mapping):
        raise TypeError("evidence must be a mapping")
    flags = ("market_contract_valid", "point_in_time_provenance", "settlement_reconciled", "leakage_checks_passed", "independent_final_test")
    hard_failures = []
    for key in flags:
        value = evidence.get(key)
        if not isinstance(value, bool):
            raise ValueError(f"{key} must be explicitly true or false")
        if not value:
            hard_failures.append(key)
    counts = {key: _count(evidence, key) for key in ("validation_observations", "final_test_observations", "rolling_origins", "bookmaker_benchmark_observations")}
    metrics = {key: _metric(evidence, key) for key in ("final_test_log_loss", "final_test_brier_score", "final_test_calibration_error", "model_minus_bookmaker_log_loss", "model_minus_bookmaker_brier_score")}
    for key in ("final_test_log_loss", "final_test_brier_score", "final_test_calibration_error"):
        if metrics[key] < 0:
            raise ValueError(f"{key} must be non-negative")
    if metrics["final_test_calibration_error"] > 1:
        raise ValueError("final_test_calibration_error must be in [0, 1]")
    floors = {
        "validation_observations": policy.minimum_validation_observations,
        "final_test_observations": policy.minimum_final_test_observations,
        "rolling_origins": policy.minimum_rolling_origins,
        "bookmaker_benchmark_observations": policy.minimum_final_test_observations,
    }
    insufficient = [f"{key} below configured floor ({counts[key]} < {floor})" for key, floor in floors.items() if counts[key] < floor]
    if metrics["final_test_calibration_error"] > policy.maximum_calibration_error:
        insufficient.append("final-test calibration error exceeds configured maximum")
    if policy.require_bookmaker_advantage and (metrics["model_minus_bookmaker_log_loss"] >= 0 or metrics["model_minus_bookmaker_brier_score"] >= 0):
        insufficient.append("model has not beaten bookmaker baseline on both proper scores")
    if hard_failures:
        status, reasons = "blocked", [f"hard evidence gate failed: {key}" for key in hard_failures]
    elif insufficient:
        status, reasons = "research_only", insufficient
    else:
        status, reasons = "shadow_candidate", ["configured evidence gates passed; human review is still required"]
    return {
        "market_id": market_id, "readiness_status": status,
        "production_approved": False, "human_review_required": True,
        "hard_gate_failures": hard_failures, "readiness_reasons": reasons,
        "counts": counts, "metrics": metrics,
        "policy": {
            "minimum_validation_observations": policy.minimum_validation_observations,
            "minimum_final_test_observations": policy.minimum_final_test_observations,
            "minimum_rolling_origins": policy.minimum_rolling_origins,
            "maximum_calibration_error": policy.maximum_calibration_error,
            "require_bookmaker_advantage": policy.require_bookmaker_advantage,
            "note": "Operational thresholds are configurable and are not universal statistical guarantees.",
        },
        "limitations": [
            "Evidence flags are caller assertions and are not independently verified.",
            "Evidence cannot be pooled across different market contracts.",
            "Shadow candidacy is not production approval or a profitability claim.",
        ],
    }

def assess_market_readiness_batch(market_evidence: Mapping[str, Mapping[str, Any]], *, policy: MarketReadinessPolicy = MarketReadinessPolicy()) -> dict[str, Any]:
    """Assess markets independently and summarize their separate statuses."""
    if not isinstance(market_evidence, Mapping) or not market_evidence:
        raise ValueError("market_evidence must contain at least one market")
    reports = {market_id: assess_market_readiness(market_id, evidence, policy=policy) for market_id, evidence in market_evidence.items()}
    counts = {status: sum(report["readiness_status"] == status for report in reports.values()) for status in ("blocked", "research_only", "shadow_candidate")}
    return {"markets": reports, "status_counts": counts, "production_approved": False,
            "interpretation": "Every market has an independent evidence status; no cross-market status inheritance is permitted."}

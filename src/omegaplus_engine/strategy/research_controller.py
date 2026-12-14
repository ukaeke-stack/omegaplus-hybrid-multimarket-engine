"""Conservative screening of append-only settled shadow evidence.

This controller emits auditable research signals only. It does not generate or
mutate strategies, run experiments, promote champions, or deploy models.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Sequence

from omegaplus_engine.strategy.shadow import ShadowForecastLedger


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _finite_nonnegative(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f"{name} must be finite and non-negative")
    return float(value)


def run_settled_evidence_screening_cycle(
    ledger: ShadowForecastLedger,
    market_id: str,
    candidate_ids: Sequence[str],
    *,
    as_of_utc: datetime,
    minimum_settled_samples: int = 100,
    brier_degradation_threshold: float = 0.02,
    log_loss_degradation_threshold: float = 0.02,
    maximum_expected_calibration_error: float = 0.10,
) -> dict:
    """Screen frozen candidate cohorts for sustained-looking degradation signals.

    Each candidate is read from the append-only shadow ledger. The function
    deliberately uses conservative point-estimate thresholds as triage only:
    it does not claim statistical significance or predictive improvement.
    Candidates below the sample floor are marked insufficient, and evidence
    recorded after the requested as-of boundary is rejected.
    """
    if not isinstance(ledger, ShadowForecastLedger):
        raise ValueError("ledger must be a ShadowForecastLedger")
    if not isinstance(market_id, str) or not market_id.strip():
        raise ValueError("market_id must be non-empty")
    if not isinstance(candidate_ids, (list, tuple)) or not candidate_ids:
        raise ValueError("candidate_ids must contain at least one candidate")
    ids = tuple(candidate_ids)
    if any(not isinstance(item, str) or not item.strip() for item in ids):
        raise ValueError("candidate IDs must be non-empty strings")
    if len(ids) != len(set(ids)):
        raise ValueError("candidate IDs must be unique")
    if isinstance(minimum_settled_samples, bool) or not isinstance(minimum_settled_samples, int) or minimum_settled_samples < 1:
        raise ValueError("minimum_settled_samples must be a positive integer")
    brier_limit = _finite_nonnegative(brier_degradation_threshold, "brier_degradation_threshold")
    log_limit = _finite_nonnegative(log_loss_degradation_threshold, "log_loss_degradation_threshold")
    calibration_limit = _finite_nonnegative(maximum_expected_calibration_error, "maximum_expected_calibration_error")
    if calibration_limit > 1:
        raise ValueError("maximum_expected_calibration_error must be within [0, 1]")
    as_of = _utc(as_of_utc, "as_of_utc")

    assessments = []
    for candidate_id in ids:
        built = ledger.build_evidence(market_id.strip(), candidate_id.strip())
        evidence = built["evidence"]
        last_settled = _utc(evidence.last_settled_at_utc, "last_settled_at_utc")
        if last_settled > as_of:
            raise ValueError("settled evidence extends beyond the requested as-of boundary")
        sample_size = evidence.settled_count
        if sample_size < minimum_settled_samples:
            assessments.append({
                "candidate_id": candidate_id.strip(),
                "status": "insufficient_evidence",
                "settled_samples": sample_size,
                "required_samples": minimum_settled_samples,
                "evidence_fingerprint": built["evidence_fingerprint"],
            })
            continue
        brier_delta = float(built["brier_score_delta"])
        log_delta = float(built["log_loss_delta"])
        ece = float(evidence.expected_calibration_error)
        if not all(math.isfinite(value) for value in (brier_delta, log_delta, ece)):
            raise ValueError("ledger returned non-finite screening metrics")
        degraded = (
            brier_delta >= brier_limit
            and log_delta >= log_limit
            and ece >= calibration_limit
        )
        assessments.append({
            "candidate_id": candidate_id.strip(),
            "benchmark_id": evidence.benchmark_id,
            "status": "research_signal" if degraded else "no_signal",
            "settled_samples": sample_size,
            "brier_score_delta": brier_delta,
            "log_loss_delta": log_delta,
            "expected_calibration_error": ece,
            "last_settled_at_utc": last_settled.isoformat().replace("+00:00", "Z"),
            "forecast_dataset_fingerprint": built["forecast_dataset_fingerprint"],
            "evidence_fingerprint": built["evidence_fingerprint"],
            "interpretation": (
                "Triage signal only; independently validate before forming a hypothesis."
                if degraded else
                "Thresholds not jointly crossed; this screen does not establish model health."
            ),
        })

    cycle_payload = {
        "market_id": market_id.strip(),
        "as_of_utc": as_of.isoformat().replace("+00:00", "Z"),
        "minimum_settled_samples": minimum_settled_samples,
        "thresholds": {
            "brier_degradation": brier_limit,
            "log_loss_degradation": log_limit,
            "expected_calibration_error": calibration_limit,
        },
        "assessments": assessments,
        "research_only": True,
        "candidate_generation_performed": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }
    cycle_id = "screening_" + hashlib.sha256(
        json.dumps(cycle_payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()[:24]
    return {"cycle_id": cycle_id, **cycle_payload}

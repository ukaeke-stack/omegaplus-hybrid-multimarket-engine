"""Fail-closed quality gates for chronological Over 2.5 evaluation evidence.

A passing report is research evidence only. It never authorizes production
promotion, model serving, wagering, or source activation.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any, Mapping


def _finite_nonnegative(value: Any, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be finite and non-negative")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field} must be finite and non-negative") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{field} must be finite and non-negative")
    return number


def _window_bounds(window: Mapping[str, Any]) -> tuple[datetime, datetime]:
    try:
        start = datetime.fromisoformat(window["window_start_utc"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(window["window_end_utc"].replace("Z", "+00:00"))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("each window requires ISO-8601 UTC start and end") from exc
    if start.tzinfo is None or end.tzinfo is None or start.utcoffset() is None or end.utcoffset() is None:
        raise ValueError("evaluation window bounds must be timezone-aware")
    start, end = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
    if start >= end:
        raise ValueError("evaluation window must have start before end")
    return start, end


def evaluate_over25_promotion_gate(
    evaluation: Mapping[str, Any],
    *,
    candidate_artifact_sha256: str,
    dataset_sha256: str,
    minimum_windows: int = 3,
    minimum_sample_per_window: int = 100,
    minimum_total_sample: int = 500,
    minimum_brier_improvement: float = 0.005,
) -> dict[str, Any]:
    """Assess stability against the evaluator's availability-safe base rate.

    Every window must meet sample thresholds and improve both Brier score and
    log loss. The aggregate Brier improvement must meet the configured margin.
    Missing/late forecasts and incomplete windows fail closed.
    """
    for name, value in (("minimum_windows", minimum_windows),
                        ("minimum_sample_per_window", minimum_sample_per_window),
                        ("minimum_total_sample", minimum_total_sample)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    margin = _finite_nonnegative(minimum_brier_improvement, "minimum_brier_improvement")
    for name, value in (("candidate_artifact_sha256", candidate_artifact_sha256),
                        ("dataset_sha256", dataset_sha256)):
        if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise ValueError(f"{name} must be a lowercase SHA-256 hex digest")
    if not isinstance(evaluation, Mapping) or evaluation.get("market") != "over_2_5_goals":
        raise ValueError("gate accepts only Over 2.5 evaluation reports")
    windows = evaluation.get("windows")
    if not isinstance(windows, list) or len(windows) < minimum_windows:
        raise ValueError("insufficient chronological validation windows")

    previous_end = None
    total = 0
    weighted_candidate_brier = 0.0
    weighted_baseline_brier = 0.0
    weighted_candidate_log = 0.0
    weighted_baseline_log = 0.0
    window_results = []
    for index, window in enumerate(windows):
        if not isinstance(window, Mapping):
            raise ValueError("window evidence must be an object")
        start, end = _window_bounds(window)
        if previous_end is not None and start <= previous_end:
            raise ValueError("validation windows overlap or are out of order")
        previous_end = end
        if window.get("status") != "scored":
            raise ValueError(f"window {index} is not fully scored")
        if window.get("missing_forecasts") != 0 or window.get("forecasts_with_late_fit_cutoff") != 0:
            raise ValueError(f"window {index} contains missing or temporally invalid forecasts")
        sample = window.get("scored_forecasts")
        if isinstance(sample, bool) or not isinstance(sample, int) or sample < minimum_sample_per_window:
            raise ValueError(f"window {index} is below the minimum sample size")
        model = window.get("model_metrics")
        baseline = window.get("base_rate_metrics")
        if not isinstance(model, Mapping) or not isinstance(baseline, Mapping):
            raise ValueError(f"window {index} lacks candidate or baseline metrics")
        candidate_brier = _finite_nonnegative(model.get("brier_score"), "candidate brier_score")
        baseline_brier = _finite_nonnegative(baseline.get("brier_score"), "baseline brier_score")
        candidate_log = _finite_nonnegative(model.get("log_loss"), "candidate log_loss")
        baseline_log = _finite_nonnegative(baseline.get("log_loss"), "baseline log_loss")
        if candidate_brier > 1 or baseline_brier > 1:
            raise ValueError("Brier scores must be between 0 and 1")
        brier_gain = baseline_brier - candidate_brier
        log_gain = baseline_log - candidate_log
        stable = brier_gain > 0 and log_gain > 0
        window_results.append({
            "window_start_utc": start.isoformat(),
            "window_end_utc": end.isoformat(),
            "sample_size": sample,
            "brier_improvement": brier_gain,
            "log_loss_improvement": log_gain,
            "stable_improvement": stable,
        })
        total += sample
        weighted_candidate_brier += candidate_brier * sample
        weighted_baseline_brier += baseline_brier * sample
        weighted_candidate_log += candidate_log * sample
        weighted_baseline_log += baseline_log * sample

    if total < minimum_total_sample:
        raise ValueError("total validation sample is below the required minimum")
    candidate_brier = weighted_candidate_brier / total
    baseline_brier = weighted_baseline_brier / total
    candidate_log = weighted_candidate_log / total
    baseline_log = weighted_baseline_log / total
    aggregate_brier_gain = baseline_brier - candidate_brier
    all_stable = all(row["stable_improvement"] for row in window_results)
    passed = all_stable and aggregate_brier_gain >= margin
    evidence = {
        "schema": "omegaplus-over25-quality-gate-v1",
        "market": "over_2_5_goals",
        "candidate_artifact_sha256": candidate_artifact_sha256,
        "dataset_sha256": dataset_sha256,
        "evaluation_method": evaluation.get("evaluation_method"),
        "window_count": len(window_results),
        "total_sample_size": total,
        "minimums": {
            "windows": minimum_windows,
            "sample_per_window": minimum_sample_per_window,
            "total_sample": minimum_total_sample,
            "brier_improvement": margin,
        },
        "aggregate_metrics": {
            "candidate_brier_score": candidate_brier,
            "baseline_brier_score": baseline_brier,
            "brier_improvement": aggregate_brier_gain,
            "candidate_log_loss": candidate_log,
            "baseline_log_loss": baseline_log,
            "log_loss_improvement": baseline_log - candidate_log,
        },
        "all_windows_stable": all_stable,
        "research_quality_gate_passed": passed,
        "lifecycle_status": "research_only",
        "promotion_eligible": False,
        "deployment_authorized": False,
        "windows": window_results,
    }
    canonical = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    evidence["evidence_sha256"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return evidence

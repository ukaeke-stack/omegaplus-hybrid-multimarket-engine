"""Paired chronological comparison of Over 2.5 candidates on identical fixtures.

This evaluator compares precomputed probabilities from two frozen candidates.
It does not fit either model, select thresholds, or authorize promotion.
"""
from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timezone
import hashlib
import json
import math
import re

from omegaplus_engine.validation.metrics import binary_classification_metrics

_SHA256 = re.compile(r"[0-9a-f]{64}")


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _fingerprint(value: str, field: str) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError(f"{field} must be a lowercase SHA-256 fingerprint")
    return value


def _probability(value: float, field: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite probability in [0, 1]")
    try:
        result = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"{field} must be a finite probability in [0, 1]") from exc
    if not math.isfinite(result) or not 0.0 <= result <= 1.0:
        raise ValueError(f"{field} must be a finite probability in [0, 1]")
    return result


def evaluate_paired_over25_candidates(
    *,
    labels: Sequence[int],
    match_ids: Sequence[str],
    kickoff_times_utc: Sequence[datetime],
    baseline_probabilities: Sequence[float],
    specialist_probabilities: Sequence[float],
    baseline_training_fingerprint: str,
    specialist_training_fingerprint: str,
    evaluation_dataset_fingerprint: str,
    baseline_fit_cutoff_utc: datetime,
    specialist_fit_cutoff_utc: datetime,
    evaluation_cutoff_utc: datetime,
    minimum_rows: int = 100,
    probability_threshold: float = 0.5,
    calibration_bins: int = 10,
) -> dict:
    """Compare two frozen Over 2.5 probability sets on the same ordered holdout.

    The caller is responsible for proving that the holdout was not used for
    fitting, feature selection, hyperparameter selection, or calibration.
    """
    arrays = (
        labels, match_ids, kickoff_times_utc,
        baseline_probabilities, specialist_probabilities,
    )
    if any(not isinstance(values, Sequence) or isinstance(values, (str, bytes)) for values in arrays):
        raise ValueError("all holdout inputs must be sequences")
    lengths = {len(values) for values in arrays}
    if len(lengths) != 1:
        raise ValueError("all holdout arrays must have equal lengths")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 2:
        raise ValueError("minimum_rows must be an integer >= 2")
    count = len(labels)
    if count < minimum_rows:
        raise ValueError(f"at least {minimum_rows} holdout rows are required")

    baseline_fp = _fingerprint(baseline_training_fingerprint, "baseline_training_fingerprint")
    specialist_fp = _fingerprint(specialist_training_fingerprint, "specialist_training_fingerprint")
    dataset_fp = _fingerprint(evaluation_dataset_fingerprint, "evaluation_dataset_fingerprint")
    baseline_cutoff = _utc(baseline_fit_cutoff_utc, "baseline_fit_cutoff_utc")
    specialist_cutoff = _utc(specialist_fit_cutoff_utc, "specialist_fit_cutoff_utc")
    evaluation_cutoff = _utc(evaluation_cutoff_utc, "evaluation_cutoff_utc")
    latest_fit_cutoff = max(baseline_cutoff, specialist_cutoff)
    if evaluation_cutoff <= latest_fit_cutoff:
        raise ValueError("evaluation cutoff must be later than both model fit cutoffs")

    ys: list[int] = []
    baseline: list[float] = []
    specialist: list[float] = []
    rows: list[dict] = []
    seen: set[str] = set()
    previous: datetime | None = None
    for index in range(count):
        label = labels[index]
        if isinstance(label, bool) or not isinstance(label, int) or label not in (0, 1):
            raise ValueError(f"labels[{index}] must be integer 0 or 1")
        match_id = match_ids[index]
        if not isinstance(match_id, str) or not match_id.strip() or match_id in seen:
            raise ValueError("holdout match IDs must be unique and non-empty")
        seen.add(match_id)
        kickoff = _utc(kickoff_times_utc[index], f"kickoff_times_utc[{index}]")
        if kickoff < latest_fit_cutoff:
            raise ValueError(f"holdout match {match_id} overlaps at least one model fit period")
        if kickoff >= evaluation_cutoff:
            raise ValueError(f"holdout match {match_id} is not before evaluation cutoff")
        if previous is not None and kickoff < previous:
            raise ValueError("holdout rows must be chronologically ordered")
        previous = kickoff
        bp = _probability(baseline_probabilities[index], f"baseline_probabilities[{index}]")
        sp = _probability(specialist_probabilities[index], f"specialist_probabilities[{index}]")
        ys.append(label)
        baseline.append(bp)
        specialist.append(sp)
        rows.append({
            "match_id": match_id,
            "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "label_over_2_5": label,
            "baseline_probability": bp,
            "specialist_probability": sp,
        })

    baseline_metrics = binary_classification_metrics(
        ys, baseline, threshold=probability_threshold, calibration_bins=calibration_bins
    )
    specialist_metrics = binary_classification_metrics(
        ys, specialist, threshold=probability_threshold, calibration_bins=calibration_bins
    )
    paired_brier_deltas = [
        (sp - label) ** 2 - (bp - label) ** 2
        for label, bp, sp in zip(ys, baseline, specialist, strict=True)
    ]
    specialist_better = sum(delta < 0 for delta in paired_brier_deltas)
    baseline_better = sum(delta > 0 for delta in paired_brier_deltas)
    evidence = {
        "schema": "omegaplus-paired-over25-candidate-comparison-v1",
        "market_scope": "over_2_5",
        "baseline_training_fingerprint": baseline_fp,
        "specialist_training_fingerprint": specialist_fp,
        "evaluation_dataset_fingerprint": dataset_fp,
        "baseline_fit_cutoff_utc": baseline_cutoff.isoformat().replace("+00:00", "Z"),
        "specialist_fit_cutoff_utc": specialist_cutoff.isoformat().replace("+00:00", "Z"),
        "evaluation_cutoff_utc": evaluation_cutoff.isoformat().replace("+00:00", "Z"),
        "baseline_metrics": baseline_metrics,
        "specialist_metrics": specialist_metrics,
        "comparison": {
            "brier_score_delta_specialist_minus_baseline": (
                specialist_metrics["brier_score"] - baseline_metrics["brier_score"]
            ),
            "log_loss_delta_specialist_minus_baseline": (
                specialist_metrics["log_loss"] - baseline_metrics["log_loss"]
            ),
            "specialist_lower_brier_fixture_count": specialist_better,
            "baseline_lower_brier_fixture_count": baseline_better,
            "equal_brier_fixture_count": count - specialist_better - baseline_better,
            "mean_paired_brier_delta_specialist_minus_baseline": sum(paired_brier_deltas) / count,
        },
        "scored_rows": rows,
    }
    encoded = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {
        **evidence,
        "evidence_fingerprint": "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "status": "paired_chronological_comparison_only",
        "promotion_eligible": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "Both probability arrays must be generated by frozen candidates without using this holdout.",
            "The caller must independently prove dataset partitioning, source provenance, and absence of feature or tuning leakage.",
            "A single holdout comparison does not establish prospective stability, betting profitability, or causal superiority.",
            "No threshold tuning, model fitting, calibration fitting, or production promotion is performed.",
        ],
    }

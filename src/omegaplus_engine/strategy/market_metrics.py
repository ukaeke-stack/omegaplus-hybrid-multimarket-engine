"""Market-neutral, fail-closed scoring primitives for binary football markets.

This module scores already-issued research forecasts. It does not fit models,
derive outcomes, authorize a market, or promote a model.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import math
from typing import Iterable


@dataclass(frozen=True, slots=True)
class BinaryForecast:
    """One immutable pre-kickoff probability and its independently settled label."""

    match_id: str
    market_id: str
    kickoff_utc: datetime
    forecasted_at_utc: datetime
    probability: float
    outcome: bool
    model_fingerprint: str
    fold_id: str

    def __post_init__(self) -> None:
        for name in ("match_id", "market_id", "model_fingerprint", "fold_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
            object.__setattr__(self, name, value.strip())
        for name in ("kickoff_utc", "forecasted_at_utc"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
            object.__setattr__(self, name, value.astimezone(timezone.utc))
        if self.forecasted_at_utc >= self.kickoff_utc:
            raise ValueError("forecast must be issued strictly before kickoff")
        if isinstance(self.probability, bool) or not isinstance(self.probability, (int, float)):
            raise ValueError("probability must be a finite number in [0, 1]")
        if not math.isfinite(self.probability) or not 0.0 <= self.probability <= 1.0:
            raise ValueError("probability must be a finite number in [0, 1]")
        object.__setattr__(self, "probability", float(self.probability))
        if not isinstance(self.outcome, bool):
            raise ValueError("outcome must be a settled boolean label")


def _loss(probability: float, outcome: bool) -> tuple[float, float]:
    target = 1.0 if outcome else 0.0
    brier = (probability - target) ** 2
    epsilon = 1e-15
    log_loss = -(target * math.log(max(epsilon, probability))
                 + (1.0 - target) * math.log(max(epsilon, 1.0 - probability)))
    return brier, log_loss


def _validate_rows(rows: Iterable[BinaryForecast], market_id: str,
                   minimum_samples: int) -> tuple[BinaryForecast, ...]:
    if not isinstance(market_id, str) or not market_id.strip():
        raise ValueError("market_id must be a non-empty string")
    if isinstance(minimum_samples, bool) or not isinstance(minimum_samples, int) or minimum_samples < 1:
        raise ValueError("minimum_samples must be a positive integer")
    values = tuple(rows)
    if len(values) < minimum_samples:
        raise ValueError("insufficient settled forecasts for the requested market")
    if any(not isinstance(row, BinaryForecast) for row in values):
        raise ValueError("rows must contain only BinaryForecast values")
    if any(row.market_id != market_id for row in values):
        raise ValueError("all forecasts must belong to the exact requested market")
    ids = [row.match_id for row in values]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate match_id values are not allowed in one model evaluation")
    if len({row.model_fingerprint for row in values}) != 1:
        raise ValueError("one evaluation must use a single model fingerprint")
    return tuple(sorted(values, key=lambda row: (row.kickoff_utc, row.match_id)))


def score_binary_market(
    forecasts: Iterable[BinaryForecast],
    *,
    market_id: str,
    minimum_samples: int = 1,
    calibration_bins: int = 10,
) -> dict:
    """Return proper scores and reliability diagnostics for one market/model only."""
    rows = _validate_rows(forecasts, market_id, minimum_samples)
    if isinstance(calibration_bins, bool) or not isinstance(calibration_bins, int) or not 2 <= calibration_bins <= 100:
        raise ValueError("calibration_bins must be an integer between 2 and 100")
    losses = [_loss(row.probability, row.outcome) for row in rows]
    buckets: list[list[BinaryForecast]] = [[] for _ in range(calibration_bins)]
    for row in rows:
        index = min(calibration_bins - 1, int(row.probability * calibration_bins))
        buckets[index].append(row)
    reliability = []
    ece = 0.0
    max_error = 0.0
    for index, bucket in enumerate(buckets):
        if not bucket:
            continue
        predicted = sum(row.probability for row in bucket) / len(bucket)
        observed = sum(row.outcome for row in bucket) / len(bucket)
        error = abs(predicted - observed)
        ece += len(bucket) / len(rows) * error
        max_error = max(max_error, error)
        reliability.append({
            "bin_lower": index / calibration_bins,
            "bin_upper": (index + 1) / calibration_bins,
            "sample_size": len(bucket),
            "mean_predicted_probability": predicted,
            "observed_frequency": observed,
            "absolute_error": error,
        })
    return {
        "market_id": market_id,
        "model_fingerprint": rows[0].model_fingerprint,
        "sample_size": len(rows),
        "positive_rate": sum(row.outcome for row in rows) / len(rows),
        "brier_score": sum(item[0] for item in losses) / len(rows),
        "log_loss": sum(item[1] for item in losses) / len(rows),
        "calibration": {
            "bin_count": calibration_bins,
            "expected_calibration_error": ece,
            "maximum_calibration_error": max_error,
            "reliability_bins": reliability,
        },
        "evaluation_status": "research_only",
        "promotion_eligible": False,
    }


def compare_paired_binary_markets(
    candidate: Iterable[BinaryForecast],
    benchmark: Iterable[BinaryForecast],
    *,
    market_id: str,
    minimum_samples: int = 1,
) -> dict:
    """Compare candidate and benchmark on exactly the same fixtures in one market."""
    candidate_rows = _validate_rows(candidate, market_id, minimum_samples)
    benchmark_rows = _validate_rows(benchmark, market_id, minimum_samples)
    candidate_by_id = {row.match_id: row for row in candidate_rows}
    benchmark_by_id = {row.match_id: row for row in benchmark_rows}
    if candidate_by_id.keys() != benchmark_by_id.keys():
        raise ValueError("candidate and benchmark must cover identical fixtures")
    pairs = [(candidate_by_id[key], benchmark_by_id[key]) for key in sorted(candidate_by_id)]
    for left, right in pairs:
        if left.kickoff_utc != right.kickoff_utc or left.outcome is not right.outcome:
            raise ValueError("paired forecasts must share kickoff and independently settled outcome")
        if left.fold_id != right.fold_id:
            raise ValueError("paired forecasts must use identical chronological fold assignments")
    candidate_losses = [_loss(left.probability, left.outcome) for left, _ in pairs]
    benchmark_losses = [_loss(right.probability, right.outcome) for _, right in pairs]
    return {
        "market_id": market_id,
        "sample_size": len(pairs),
        "candidate_model_fingerprint": pairs[0][0].model_fingerprint,
        "benchmark_model_fingerprint": pairs[0][1].model_fingerprint,
        "brier_score_difference_candidate_minus_benchmark":
            sum(a[0] - b[0] for a, b in zip(candidate_losses, benchmark_losses)) / len(pairs),
        "log_loss_difference_candidate_minus_benchmark":
            sum(a[1] - b[1] for a, b in zip(candidate_losses, benchmark_losses)) / len(pairs),
        "evaluation_status": "research_only",
        "promotion_eligible": False,
    }

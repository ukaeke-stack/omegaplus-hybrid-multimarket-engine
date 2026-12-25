"""Chronological, market-isolated evaluation of already-issued binary forecasts.

This layer validates fold membership and forecast timing before delegating proper
scoring to market_metrics. It does not fit models, settle results, or promote.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable, Sequence

from omegaplus_engine.strategy.market_metrics import (
    BinaryForecast,
    score_binary_market,
)


@dataclass(frozen=True, slots=True)
class BinaryEvaluationFold:
    fold_id: str
    fit_cutoff_utc: datetime
    evaluation_start_utc: datetime
    evaluation_end_utc: datetime

    def __post_init__(self) -> None:
        if not isinstance(self.fold_id, str) or not self.fold_id.strip():
            raise ValueError("fold_id must be a non-empty string")
        for name in ("fit_cutoff_utc", "evaluation_start_utc", "evaluation_end_utc"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
            object.__setattr__(self, name, value.astimezone(timezone.utc))
        if not self.fit_cutoff_utc < self.evaluation_start_utc < self.evaluation_end_utc:
            raise ValueError("fold must satisfy fit_cutoff < evaluation_start < evaluation_end")


def evaluate_chronological_binary_market(
    forecasts: Iterable[BinaryForecast],
    folds: Sequence[BinaryEvaluationFold],
    *,
    market_id: str,
    minimum_samples_per_fold: int = 1,
    minimum_total_samples: int = 1,
    calibration_bins: int = 10,
) -> dict:
    """Score one market across predeclared, non-overlapping chronological folds.

    Each forecast must be issued at or after its fold's fit cutoff and strictly
    before kickoff. Its kickoff must lie inside that fold's evaluation interval.
    This enforces the correct temporal order: fit cutoff <= forecast issue time
    < kickoff. Forecasts are already settled; source adjudication remains an
    upstream obligation.
    """
    for name, value in (
        ("minimum_samples_per_fold", minimum_samples_per_fold),
        ("minimum_total_samples", minimum_total_samples),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    if isinstance(calibration_bins, bool) or not isinstance(calibration_bins, int) or not 2 <= calibration_bins <= 100:
        raise ValueError("calibration_bins must be an integer between 2 and 100")

    fold_values = tuple(folds)
    if not fold_values or any(not isinstance(fold, BinaryEvaluationFold) for fold in fold_values):
        raise ValueError("at least one valid BinaryEvaluationFold is required")
    if len({fold.fold_id for fold in fold_values}) != len(fold_values):
        raise ValueError("fold_id values must be unique")
    ordered = tuple(sorted(fold_values, key=lambda fold: fold.evaluation_start_utc))
    if ordered != fold_values:
        raise ValueError("folds must be supplied in chronological order")
    for previous, current in zip(ordered, ordered[1:]):
        if current.evaluation_start_utc < previous.evaluation_end_utc:
            raise ValueError("evaluation folds must not overlap")
        if current.fit_cutoff_utc < previous.fit_cutoff_utc:
            raise ValueError("fold fit cutoffs must be non-decreasing")

    rows = tuple(forecasts)
    if any(not isinstance(row, BinaryForecast) for row in rows):
        raise ValueError("forecasts must contain only BinaryForecast values")
    if any(row.market_id != market_id for row in rows):
        raise ValueError("all forecasts must belong to the exact requested market")
    if len(rows) < minimum_total_samples:
        raise ValueError("insufficient total settled forecasts for the requested market")
    if len({row.model_fingerprint for row in rows}) > 1:
        raise ValueError("one chronological evaluation must use a single model fingerprint")

    by_fold = {fold.fold_id: [] for fold in ordered}
    seen_fixture_ids: set[str] = set()
    fold_map = {fold.fold_id: fold for fold in ordered}
    for row in rows:
        if row.fold_id not in fold_map:
            raise ValueError(f"forecast references unknown fold_id: {row.fold_id}")
        fold = fold_map[row.fold_id]
        if row.forecasted_at_utc < fold.fit_cutoff_utc:
            raise ValueError("forecast must be issued at or after its fold fit cutoff")
        if not fold.evaluation_start_utc <= row.kickoff_utc < fold.evaluation_end_utc:
            raise ValueError("forecast kickoff must fall inside its assigned evaluation fold")
        if row.match_id in seen_fixture_ids:
            raise ValueError("a fixture may appear only once across the chronological evaluation")
        seen_fixture_ids.add(row.match_id)
        by_fold[row.fold_id].append(row)

    fold_results = []
    for fold in ordered:
        fold_rows = by_fold[fold.fold_id]
        if len(fold_rows) < minimum_samples_per_fold:
            raise ValueError(f"fold {fold.fold_id} has fewer than minimum_samples_per_fold")
        metrics = score_binary_market(
            fold_rows,
            market_id=market_id,
            minimum_samples=minimum_samples_per_fold,
            calibration_bins=calibration_bins,
        )
        fold_results.append({
            "fold_id": fold.fold_id,
            "fit_cutoff_utc": fold.fit_cutoff_utc.isoformat(),
            "evaluation_start_utc": fold.evaluation_start_utc.isoformat(),
            "evaluation_end_utc": fold.evaluation_end_utc.isoformat(),
            "metrics": metrics,
        })

    aggregate = score_binary_market(
        rows,
        market_id=market_id,
        minimum_samples=minimum_total_samples,
        calibration_bins=calibration_bins,
    )
    return {
        "market_id": market_id,
        "model_fingerprint": aggregate["model_fingerprint"],
        "fold_count": len(fold_results),
        "folds": fold_results,
        "aggregate": aggregate,
        "evaluation_status": "research_only",
        "promotion_eligible": False,
    }

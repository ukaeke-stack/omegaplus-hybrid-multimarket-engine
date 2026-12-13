"""Availability-aware rolling-origin evaluation for 1X2 forecasts.

Forecasts are scored only when generated before kickoff and fitted before the
evaluation window. The comparator is a historical outcome-frequency baseline
using only results available before each window begins.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence

from omegaplus_engine.validation.metrics import multiclass_metrics


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class Historical1X2Outcome:
    match_id: str
    kickoff_utc: datetime
    result_available_at_utc: datetime
    outcome: int  # 0 = home win, 1 = draw, 2 = away win


@dataclass(frozen=True, slots=True)
class OneXTwoForecast:
    match_id: str
    kickoff_utc: datetime
    forecast_generated_at_utc: datetime
    model_fit_cutoff_utc: datetime
    probabilities: tuple[float, float, float]


@dataclass(frozen=True, slots=True)
class EvaluationWindow:
    start_utc: datetime
    end_utc: datetime


def evaluate_1x2_walk_forward(
    outcomes: Sequence[Historical1X2Outcome],
    forecasts: Sequence[OneXTwoForecast],
    windows: Sequence[EvaluationWindow],
    *,
    minimum_history: int = 100,
    minimum_evaluation: int = 30,
) -> dict:
    """Compare frozen 1X2 forecasts with a leakage-safe historical base rate."""
    if not outcomes or not windows:
        raise ValueError("outcomes and windows must not be empty")
    for name, value in (("minimum_history", minimum_history),
                        ("minimum_evaluation", minimum_evaluation)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")

    outcome_by_id: dict[str, Historical1X2Outcome] = {}
    for row in outcomes:
        if not isinstance(row.match_id, str) or not row.match_id.strip() or row.match_id in outcome_by_id:
            raise ValueError("outcome match_id values must be unique and non-empty")
        _utc(row.kickoff_utc, "outcome kickoff_utc")
        available = _utc(row.result_available_at_utc, "result_available_at_utc")
        if available < _utc(row.kickoff_utc, "outcome kickoff_utc"):
            raise ValueError(f"result for {row.match_id} is marked available before kickoff")
        if isinstance(row.outcome, bool) or not isinstance(row.outcome, int) or row.outcome not in (0, 1, 2):
            raise ValueError("1X2 outcome must be 0 (home), 1 (draw), or 2 (away)")
        outcome_by_id[row.match_id] = row

    forecast_by_id: dict[str, OneXTwoForecast] = {}
    for row in forecasts:
        if not isinstance(row.match_id, str) or not row.match_id.strip() or row.match_id in forecast_by_id:
            raise ValueError("forecast match_id values must be unique and non-empty")
        kickoff = _utc(row.kickoff_utc, "forecast kickoff_utc")
        generated = _utc(row.forecast_generated_at_utc, "forecast_generated_at_utc")
        fit_cutoff = _utc(row.model_fit_cutoff_utc, "model_fit_cutoff_utc")
        if generated > kickoff:
            raise ValueError(f"forecast {row.match_id} was generated after kickoff")
        if fit_cutoff >= kickoff:
            raise ValueError(f"forecast {row.match_id} has a non-pre-match fit cutoff")
        if fit_cutoff > generated:
            raise ValueError(f"forecast {row.match_id} was generated before its model fit cutoff")
        try:
            probs = tuple(float(value) for value in row.probabilities)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("1X2 forecasts require three finite probabilities summing to 1") from exc
        if len(probs) != 3 or any(not math.isfinite(p) or p < 0 or p > 1 for p in probs):
            raise ValueError("1X2 forecasts require three finite probabilities in [0, 1]")
        if not math.isclose(sum(probs), 1.0, rel_tol=0.0, abs_tol=1e-8):
            raise ValueError("1X2 forecast probabilities must sum to 1")
        if row.match_id not in outcome_by_id:
            raise ValueError(f"forecast {row.match_id} has no matching outcome")
        if _utc(outcome_by_id[row.match_id].kickoff_utc, "outcome kickoff_utc") != kickoff:
            raise ValueError(f"forecast kickoff does not match outcome for {row.match_id}")
        forecast_by_id[row.match_id] = row

    normalized = sorted(
        ((_utc(w.start_utc, "window start_utc"), _utc(w.end_utc, "window end_utc"))
         for w in windows), key=lambda item: item[0]
    )
    for index, (start, end) in enumerate(normalized):
        if start >= end:
            raise ValueError("evaluation windows must have start before end")
        if index and start < normalized[index - 1][1]:
            raise ValueError("evaluation windows must not overlap")

    reports = []
    for start, end in normalized:
        history = [
            row for row in outcome_by_id.values()
            if _utc(row.kickoff_utc, "outcome kickoff_utc") < start
            and _utc(row.result_available_at_utc, "result_available_at_utc") < start
        ]
        test_rows = [
            row for row in outcome_by_id.values()
            if start <= _utc(row.kickoff_utc, "outcome kickoff_utc") < end
        ]
        scored: list[tuple[int, tuple[float, float, float]]] = []
        missing = late_fit = 0
        for outcome in test_rows:
            forecast = forecast_by_id.get(outcome.match_id)
            if forecast is None:
                missing += 1
                continue
            if _utc(forecast.model_fit_cutoff_utc, "model_fit_cutoff_utc") >= start:
                late_fit += 1
                continue
            scored.append((outcome.outcome, tuple(float(p) for p in forecast.probabilities)))

        report = {
            "window_start_utc": start.isoformat(),
            "window_end_utc": end.isoformat(),
            "historical_baseline_rows": len(history),
            "evaluation_fixtures": len(test_rows),
            "scored_forecasts": len(scored),
            "missing_forecasts": missing,
            "forecasts_with_late_fit_cutoff": late_fit,
            "status": "scored",
        }
        if len(history) < minimum_history:
            report["status"] = "insufficient_history"
        elif len(scored) < minimum_evaluation:
            report["status"] = "insufficient_evaluation_sample"
        else:
            counts = [sum(row.outcome == label for row in history) for label in range(3)]
            total = len(history)
            baseline = [count / total for count in counts]
            labels = [label for label, _ in scored]
            model_probs = [list(probabilities) for _, probabilities in scored]
            baseline_probs = [baseline] * len(scored)
            model_metrics = multiclass_metrics(labels, model_probs)
            baseline_metrics = multiclass_metrics(labels, baseline_probs)
            report.update({
                "historical_1x2_rates": {
                    "home_win": baseline[0], "draw": baseline[1], "away_win": baseline[2]
                },
                "model_metrics": model_metrics,
                "base_rate_metrics": baseline_metrics,
                "model_minus_baseline_log_loss": (
                    model_metrics["log_loss"] - baseline_metrics["log_loss"]
                ),
                "model_minus_baseline_brier": (
                    model_metrics["brier_score"] - baseline_metrics["brier_score"]
                ),
            })
        reports.append(report)

    return {
        "market": "full_time_1x2",
        "evaluation_method": "rolling_origin_availability_aware",
        "outcome_encoding": {"0": "home_win", "1": "draw", "2": "away_win"},
        "window_count": len(reports),
        "windows": reports,
        "limitations": [
            "Forecast provenance and feature correctness must be audited separately.",
            "The evaluator does not fit models or establish provider data completeness.",
            "The historical frequency baseline is a comparator, not a production prediction.",
        ],
    }

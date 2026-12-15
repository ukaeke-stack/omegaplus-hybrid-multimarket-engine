"""Availability-aware rolling-origin evaluation for one research market.

Scores frozen, pre-match forecasts in chronological windows against a
historical frequency benchmark built only from outcomes available before each
window. It does not fit models, tune thresholds, or authorize promotion.
"""
from __future__ import annotations

from datetime import datetime, timezone
from collections.abc import Mapping, Sequence
from typing import Any

from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.validation.metrics import binary_classification_metrics, multiclass_metrics


def _time(value: object, field: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def evaluate_market_walk_forward(
    market_id: str,
    outcomes: Sequence[Mapping[str, Any]],
    forecasts: Sequence[Mapping[str, Any]],
    windows: Sequence[Mapping[str, str]],
    *,
    minimum_history: int = 100,
    minimum_evaluation: int = 30,
    calibration_bins: int = 10,
) -> dict[str, Any]:
    """Evaluate a single research market across non-overlapping time windows.

    Outcome rows: match_id, kickoff_utc, result_available_at_utc, outcome.
    Forecast rows: match_id, kickoff_utc, forecast_generated_at_utc,
    model_fit_cutoff_utc, probabilities (exact catalogue outcome keys).
    Window rows: start_utc, end_utc. Timestamps must be timezone-aware ISO-8601.
    """
    market = get_market(market_id)
    if market.status != "research":
        raise ValueError(f"market {market_id} is not enabled for research evaluation")
    if market.probability_kind == "event_set":
        raise ValueError("event_set markets require a dedicated event-wise evaluation contract")
    if not isinstance(outcomes, Sequence) or isinstance(outcomes, (str, bytes)) or not outcomes:
        raise ValueError("outcomes must be a non-empty sequence")
    if not isinstance(forecasts, Sequence) or isinstance(forecasts, (str, bytes)):
        raise ValueError("forecasts must be a sequence")
    if not isinstance(windows, Sequence) or isinstance(windows, (str, bytes)) or not windows:
        raise ValueError("windows must be a non-empty sequence")
    for name, value in (("minimum_history", minimum_history), ("minimum_evaluation", minimum_evaluation),
                        ("calibration_bins", calibration_bins)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")

    by_id: dict[str, dict[str, Any]] = {}
    for index, row in enumerate(outcomes):
        if not isinstance(row, Mapping):
            raise ValueError(f"outcomes[{index}] must be an object")
        mid = row.get("match_id")
        if not isinstance(mid, str) or not mid.strip() or mid in by_id:
            raise ValueError("outcome match_id values must be unique and non-empty")
        kickoff = _time(row.get("kickoff_utc"), "kickoff_utc")
        available = _time(row.get("result_available_at_utc"), "result_available_at_utc")
        if available < kickoff:
            raise ValueError(f"result for {mid} is available before kickoff")
        if row.get("outcome") not in market.outcomes:
            raise ValueError(f"outcome for {mid} is outside market {market_id}")
        by_id[mid] = {**row, "_kickoff": kickoff, "_available": available}

    forecast_by_id: dict[str, dict[str, Any]] = {}
    for index, row in enumerate(forecasts):
        if not isinstance(row, Mapping):
            raise ValueError(f"forecasts[{index}] must be an object")
        mid = row.get("match_id")
        if not isinstance(mid, str) or not mid.strip() or mid in forecast_by_id:
            raise ValueError("forecast match_id values must be unique and non-empty")
        kickoff = _time(row.get("kickoff_utc"), "forecast kickoff_utc")
        generated = _time(row.get("forecast_generated_at_utc"), "forecast_generated_at_utc")
        fit_cutoff = _time(row.get("model_fit_cutoff_utc"), "model_fit_cutoff_utc")
        if mid not in by_id or kickoff != by_id[mid]["_kickoff"]:
            raise ValueError(f"forecast {mid} has no matching outcome or kickoff")
        if generated > kickoff:
            raise ValueError(f"forecast {mid} was generated after kickoff")
        if fit_cutoff >= kickoff:
            raise ValueError(f"forecast {mid} has a non-pre-match fit cutoff")
        probs = row.get("probabilities")
        if not isinstance(probs, Mapping) or set(probs) != set(market.outcomes):
            raise ValueError(f"forecast {mid} probabilities must exactly match market outcomes")
        clean = {}
        for name in market.outcomes:
            value = probs[name]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"{mid}.{name} must be a finite probability")
            value = float(value)
            if not 0 <= value <= 1 or value != value or value in (float("inf"), float("-inf")):
                raise ValueError(f"{mid}.{name} must be a finite probability in [0, 1]")
            clean[name] = value
        if abs(sum(clean.values()) - 1.0) > 1e-8:
            raise ValueError(f"forecast {mid} probabilities must sum to one")
        forecast_by_id[mid] = {**row, "_kickoff": kickoff, "_fit": fit_cutoff, "_probabilities": clean}

    normalized = []
    for index, window in enumerate(windows):
        if not isinstance(window, Mapping):
            raise ValueError(f"windows[{index}] must be an object")
        start = _time(window.get("start_utc"), "window start_utc")
        end = _time(window.get("end_utc"), "window end_utc")
        if start >= end:
            raise ValueError("evaluation windows must have start before end")
        normalized.append((start, end))
    normalized.sort()
    for index in range(1, len(normalized)):
        if normalized[index][0] < normalized[index - 1][1]:
            raise ValueError("evaluation windows must not overlap")

    reports = []
    names = tuple(market.outcomes)
    for start, end in normalized:
        history = [r for r in by_id.values() if r["_kickoff"] < start and r["_available"] < start]
        test = [r for r in by_id.values() if start <= r["_kickoff"] < end]
        scored, missing, late_fit = [], 0, 0
        for outcome in test:
            forecast = forecast_by_id.get(outcome["match_id"])
            if forecast is None:
                missing += 1
                continue
            if forecast["_fit"] >= start:
                late_fit += 1
                continue
            scored.append((names.index(outcome["outcome"]), forecast["_probabilities"]))
        report = {
            "window_start_utc": start.isoformat(), "window_end_utc": end.isoformat(),
            "historical_baseline_rows": len(history), "evaluation_fixtures": len(test),
            "scored_forecasts": len(scored), "missing_forecasts": missing,
            "forecasts_with_late_fit_cutoff": late_fit, "status": "scored",
        }
        if len(history) < minimum_history:
            report["status"] = "insufficient_history"
        elif len(scored) < minimum_evaluation:
            report["status"] = "insufficient_evaluation_sample"
        else:
            counts = [sum(r["outcome"] == name for r in history) for name in names]
            total = sum(counts)
            baseline = [count / total for count in counts]
            labels = [label for label, _ in scored]
            model_rows = [[p[name] for name in names] for _, p in scored]
            baseline_rows = [baseline] * len(scored)
            if market.probability_kind == "binary":
                model_metrics = binary_classification_metrics(
                    [int(label == 0) for label in labels],
                    [row[0] for row in model_rows], calibration_bins=calibration_bins,
                )
                baseline_metrics = binary_classification_metrics(
                    [int(label == 0) for label in labels],
                    [baseline[0]] * len(labels), calibration_bins=calibration_bins,
                )
            else:
                model_metrics = multiclass_metrics(labels, model_rows)
                baseline_metrics = multiclass_metrics(labels, baseline_rows)
            report.update({
                "historical_outcome_rates": dict(zip(names, baseline, strict=True)),
                "model_metrics": model_metrics, "historical_frequency_baseline_metrics": baseline_metrics,
                "model_minus_baseline_brier": model_metrics["brier_score"] - baseline_metrics["brier_score"],
                "calibration_method": "fixed_probability_bins" if market.probability_kind == "binary" else "not_applicable_multiclass",
            })
        reports.append(report)

    return {
        "market_id": market_id, "evaluation_method": "rolling_origin_availability_aware",
        "window_count": len(reports), "windows": reports, "markets_pooled": False,
        "promotion_eligible": False,
        "limitations": [
            "Forecast provenance, feature availability, and source completeness require separate audits.",
            "Historical-frequency benchmark is not a trained competing model.",
            "Calibration-bin estimates are descriptive and require adequate per-bin sample sizes.",
            "This evaluator does not fit models, tune calibrators, or authorize market activation.",
        ],
    }

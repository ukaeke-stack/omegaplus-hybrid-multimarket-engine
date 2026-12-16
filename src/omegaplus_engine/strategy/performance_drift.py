"""Leakage-safe descriptive drift diagnostics for prospective shadow forecasts."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import random
from typing import Mapping

from omegaplus_engine.strategy.shadow import _calibration, _scores


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _fingerprint(payload: object) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _percentile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower, upper = math.floor(position), math.ceil(position)
    if lower == upper:
        return ordered[lower]
    return ordered[lower] + (ordered[upper] - ordered[lower]) * (position - lower)


class ShadowPerformanceDriftAnalyzer:
    """Compare two explicit, non-overlapping kickoff windows of settled forecasts.

    Signals are diagnostics only. They do not establish causal drift, alter a
    strategy, or trigger promotion/rollback decisions.
    """

    def __init__(self, ledger: object) -> None:
        if not callable(getattr(ledger, "list_forecasts", None)) or not callable(
            getattr(ledger, "list_settlements", None)
        ):
            raise ValueError("ledger must expose list_forecasts and list_settlements")
        self.ledger = ledger

    def _window(
        self, forecasts: list[dict], settlements: Mapping[str, dict],
        start: datetime, end: datetime, minimum_samples: int,
    ) -> dict:
        selected = []
        for forecast in forecasts:
            kickoff = _utc(datetime.fromisoformat(forecast["kickoff_utc"].replace("Z", "+00:00")),
                           "forecast kickoff")
            if start <= kickoff < end:
                selected.append(forecast)
        if not selected:
            raise ValueError("drift window contains no registered forecasts")
        settled = [row for row in selected if row["match_id"] in settlements]
        if len(settled) < minimum_samples:
            raise ValueError(
                f"drift window requires at least {minimum_samples} settled samples; found {len(settled)}"
            )
        probabilities = [float(row["candidate_probability"]) for row in settled]
        outcomes = [int(settlements[row["match_id"]]["outcome"]) for row in settled]
        if any(not math.isfinite(p) or not 0 <= p <= 1 for p in probabilities):
            raise ValueError("forecast probabilities must be finite and within [0, 1]")
        ece, mce = _calibration(probabilities, outcomes)
        return {
            "forecast_count": len(selected),
            "settled_count": len(settled),
            "settlement_coverage": len(settled) / len(selected),
            "mean_predicted_probability": sum(probabilities) / len(probabilities),
            "observed_outcome_rate": sum(outcomes) / len(outcomes),
            "expected_calibration_error": ece,
            "maximum_calibration_error": mce,
            **_scores(probabilities, outcomes),
            "probabilities": probabilities,
            "outcomes": outcomes,
            "match_ids": [row["match_id"] for row in settled],
        }

    def analyze(
        self,
        market_id: str,
        candidate_id: str,
        *,
        baseline_start_utc: datetime,
        baseline_end_utc: datetime,
        recent_start_utc: datetime,
        recent_end_utc: datetime,
        minimum_samples: int = 30,
        bootstrap_replicates: int = 2000,
        mean_prediction_shift_threshold: float = 0.10,
        outcome_rate_shift_threshold: float = 0.10,
    ) -> dict:
        for name, value in (("market_id", market_id), ("candidate_id", candidate_id)):
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        baseline_start = _utc(baseline_start_utc, "baseline_start_utc")
        baseline_end = _utc(baseline_end_utc, "baseline_end_utc")
        recent_start = _utc(recent_start_utc, "recent_start_utc")
        recent_end = _utc(recent_end_utc, "recent_end_utc")
        if baseline_end <= baseline_start or recent_end <= recent_start:
            raise ValueError("each drift window must have positive duration")
        if recent_start < baseline_end:
            raise ValueError("baseline and recent windows must be chronological and non-overlapping")
        if isinstance(minimum_samples, bool) or not isinstance(minimum_samples, int) or minimum_samples < 2:
            raise ValueError("minimum_samples must be an integer of at least 2")
        if isinstance(bootstrap_replicates, bool) or not isinstance(bootstrap_replicates, int) or not 100 <= bootstrap_replicates <= 10000:
            raise ValueError("bootstrap_replicates must be between 100 and 10000")
        for name, value in (
            ("mean_prediction_shift_threshold", mean_prediction_shift_threshold),
            ("outcome_rate_shift_threshold", outcome_rate_shift_threshold),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 < value <= 1:
                raise ValueError(f"{name} must be finite and within (0, 1]")

        forecasts = self.ledger.list_forecasts(market_id, candidate_id)
        settlement_rows = self.ledger.list_settlements(market_id, candidate_id)
        settlements = {row["match_id"]: row for row in settlement_rows}
        forecast_ids = {row["match_id"] for row in forecasts}
        if any(match_id not in forecast_ids for match_id in settlements):
            raise ValueError("settlement exists outside the registered forecast cohort")

        baseline = self._window(
            forecasts, settlements, baseline_start, baseline_end, minimum_samples
        )
        recent = self._window(
            forecasts, settlements, recent_start, recent_end, minimum_samples
        )
        baseline_probabilities, baseline_outcomes = baseline.pop("probabilities"), baseline.pop("outcomes")
        recent_probabilities, recent_outcomes = recent.pop("probabilities"), recent.pop("outcomes")
        baseline_ids, recent_ids = baseline.pop("match_ids"), recent.pop("match_ids")

        fixture_payload = {
            "market_id": market_id.strip(),
            "candidate_id": candidate_id.strip(),
            "baseline": {
                "start": baseline_start.isoformat(), "end": baseline_end.isoformat(),
                "match_ids": baseline_ids,
            },
            "recent": {
                "start": recent_start.isoformat(), "end": recent_end.isoformat(),
                "match_ids": recent_ids,
            },
            "forecasts": [
                {
                    "match_id": row["match_id"],
                    "forecast_fingerprint": row["forecast_fingerprint"],
                    "candidate_probability": row["candidate_probability"],
                    "forecast_at_utc": row["forecast_at_utc"],
                }
                for row in forecasts if row["match_id"] in set(baseline_ids + recent_ids)
            ],
            "settlements": [
                {key: row[key] for key in (
                    "match_id", "outcome", "settlement_fingerprint", "settled_at_utc"
                )}
                for row in settlement_rows if row["match_id"] in set(baseline_ids + recent_ids)
            ],
        }
        cohort_fingerprint = _fingerprint(fixture_payload)
        rng = random.Random(int(cohort_fingerprint[7:23], 16))
        brier_deltas, log_loss_deltas = [], []
        for _ in range(bootstrap_replicates):
            baseline_indices = [
                rng.randrange(len(baseline_probabilities))
                for _ in baseline_probabilities
            ]
            recent_indices = [
                rng.randrange(len(recent_probabilities))
                for _ in recent_probabilities
            ]
            bp = [baseline_probabilities[index] for index in baseline_indices]
            by = [baseline_outcomes[index] for index in baseline_indices]
            rp = [recent_probabilities[index] for index in recent_indices]
            ry = [recent_outcomes[index] for index in recent_indices]
            brier_deltas.append(_scores(rp, ry)["brier_score"] - _scores(bp, by)["brier_score"])
            log_loss_deltas.append(_scores(rp, ry)["log_loss"] - _scores(bp, by)["log_loss"])

        brier_ci = [_percentile(brier_deltas, 0.025), _percentile(brier_deltas, 0.975)]
        log_loss_ci = [_percentile(log_loss_deltas, 0.025), _percentile(log_loss_deltas, 0.975)]
        changes = {
            "mean_predicted_probability": recent["mean_predicted_probability"] - baseline["mean_predicted_probability"],
            "observed_outcome_rate": recent["observed_outcome_rate"] - baseline["observed_outcome_rate"],
            "brier_score": recent["brier_score"] - baseline["brier_score"],
            "log_loss": recent["log_loss"] - baseline["log_loss"],
            "expected_calibration_error": recent["expected_calibration_error"] - baseline["expected_calibration_error"],
            "maximum_calibration_error": recent["maximum_calibration_error"] - baseline["maximum_calibration_error"],
            "settlement_coverage": recent["settlement_coverage"] - baseline["settlement_coverage"],
        }
        signals = {
            "mean_prediction_shift": abs(changes["mean_predicted_probability"]) >= mean_prediction_shift_threshold,
            "outcome_rate_shift": abs(changes["observed_outcome_rate"]) >= outcome_rate_shift_threshold,
            "brier_degradation_supported": brier_ci[0] > 0,
            "log_loss_degradation_supported": log_loss_ci[0] > 0,
            "calibration_error_increased": changes["expected_calibration_error"] > 0,
            "settlement_coverage_decreased": changes["settlement_coverage"] < 0,
        }
        report = {
            "market_id": market_id.strip(),
            "candidate_id": candidate_id.strip(),
            "baseline_window": baseline,
            "recent_window": recent,
            "changes_recent_minus_baseline": changes,
            "bootstrap_confidence_intervals_95": {
                "brier_score_delta": brier_ci,
                "log_loss_delta": log_loss_ci,
            },
            "drift_signals": signals,
            "minimum_samples_per_window": minimum_samples,
            "bootstrap_replicates": bootstrap_replicates,
            "cohort_fingerprint": cohort_fingerprint,
            "interpretation": (
                "Descriptive drift diagnostics only; signals are not causal proof "
                "and must not automatically promote, disable, or roll back a strategy."
            ),
        }
        report["report_fingerprint"] = _fingerprint(report)
        return report

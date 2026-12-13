"""Repeated chronological market calibration evaluation across untouched test origins."""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timezone

from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.validation.calibration import TemperatureScaler
from omegaplus_engine.validation.calibration_evaluation import _metrics, _utc


@dataclass(frozen=True, slots=True)
class MarketEvaluationOrigin:
    """One calibration block followed by one untouched test block."""

    calibration_labels: Sequence[int]
    calibration_probabilities: Sequence[Sequence[float]]
    test_labels: Sequence[int]
    test_probabilities: Sequence[Sequence[float]]
    calibration_end_utc: datetime
    test_start_utc: datetime
    test_end_utc: datetime


def _validate_market_rows(market_id: str, labels, rows, *, name: str, width: int) -> None:
    if not labels or len(labels) != len(rows):
        raise ValueError(f"{name} labels and probabilities must have equal non-zero length")
    for index, (label, row) in enumerate(zip(labels, rows, strict=True)):
        if isinstance(label, bool) or not isinstance(label, int) or not 0 <= label < width:
            raise ValueError(f"{name}_labels[{index}] is outside market {market_id!r} outcome range")
        if len(row) != width:
            raise ValueError(
                f"{name}_probabilities[{index}] must contain {width} outcomes "
                f"for market {market_id!r}"
            )


def _summary(values: list[float]) -> dict:
    mean = sum(values) / len(values)
    variance = sum((value - mean) ** 2 for value in values) / len(values)
    return {
        "mean": mean,
        "population_stddev": math.sqrt(variance),
        "minimum": min(values),
        "maximum": max(values),
    }


def evaluate_rolling_market_origins(
    market_id: str,
    origins: Sequence[MarketEvaluationOrigin],
    *,
    minimum_origins: int = 3,
    minimum_calibration_samples: int = 20,
) -> dict:
    """Fit calibration independently per origin and aggregate later test results.

    Test windows must be strictly chronological and non-overlapping. Calibration
    windows may expand and may include data from earlier completed test windows,
    but never the current or a future test window. The caller remains responsible
    for proving point-in-time feature, label, and settlement availability.
    """
    market = get_market(market_id)
    if market.probability_kind not in {"binary", "categorical"}:
        raise ValueError(
            f"market {market_id!r} uses {market.probability_kind!r}; "
            "rolling calibration requires mutually exclusive outcomes"
        )
    if isinstance(minimum_origins, bool) or not isinstance(minimum_origins, int) or minimum_origins < 2:
        raise ValueError("minimum_origins must be an integer of at least 2")
    if len(origins) < minimum_origins:
        raise ValueError(f"at least {minimum_origins} rolling origins are required")
    if isinstance(minimum_calibration_samples, bool) or not isinstance(minimum_calibration_samples, int) or minimum_calibration_samples < 2:
        raise ValueError("minimum_calibration_samples must be an integer of at least 2")

    width = len(market.outcomes)
    previous_test_end = None
    reports = []
    pooled_labels: list[int] = []
    pooled_raw: list[list[float]] = []
    pooled_calibrated: list[list[float]] = []

    for index, origin in enumerate(origins):
        if not isinstance(origin, MarketEvaluationOrigin):
            raise TypeError("origins must contain MarketEvaluationOrigin instances")
        calibration_end = _utc(origin.calibration_end_utc, f"origins[{index}].calibration_end_utc")
        test_start = _utc(origin.test_start_utc, f"origins[{index}].test_start_utc")
        test_end = _utc(origin.test_end_utc, f"origins[{index}].test_end_utc")
        if previous_test_end is not None and test_start <= previous_test_end:
            raise ValueError("rolling test windows must be strictly chronological and non-overlapping")
        if calibration_end >= test_start:
            raise ValueError(f"origin {index} calibration must end before its test starts")
        if test_end < test_start:
            raise ValueError(f"origin {index} test_end_utc must not precede test_start_utc")
        _validate_market_rows(
            market_id, origin.calibration_labels, origin.calibration_probabilities,
            name=f"origin_{index}_calibration", width=width,
        )
        _validate_market_rows(
            market_id, origin.test_labels, origin.test_probabilities,
            name=f"origin_{index}_test", width=width,
        )
        scaler = TemperatureScaler.fit(
            origin.calibration_labels,
            origin.calibration_probabilities,
            minimum_samples=minimum_calibration_samples,
        )
        calibrated_rows = scaler.transform(origin.test_probabilities)
        raw_metrics = _metrics(origin.test_labels, origin.test_probabilities)
        calibrated_metrics = _metrics(origin.test_labels, calibrated_rows)
        reports.append({
            "origin": index + 1,
            "calibration_end_utc": calibration_end.isoformat(),
            "test_start_utc": test_start.isoformat(),
            "test_end_utc": test_end.isoformat(),
            "calibration_sample_size": scaler.calibration_sample_size,
            "test_sample_size": len(origin.test_labels),
            "temperature": scaler.temperature,
            "raw_test_metrics": raw_metrics,
            "calibrated_test_metrics": calibrated_metrics,
            "calibrated_minus_raw": {
                key: calibrated_metrics[key] - raw_metrics[key]
                for key in ("log_loss", "brier_score", "accuracy")
            },
        })
        pooled_labels.extend(origin.test_labels)
        pooled_raw.extend([list(row) for row in origin.test_probabilities])
        pooled_calibrated.extend(calibrated_rows)
        previous_test_end = test_end

    pooled_raw_metrics = _metrics(pooled_labels, pooled_raw)
    pooled_calibrated_metrics = _metrics(pooled_labels, pooled_calibrated)
    metric_names = ("log_loss", "brier_score", "accuracy")
    origin_deltas = {
        metric: _summary([row["calibrated_minus_raw"][metric] for row in reports])
        for metric in metric_names
    }
    return {
        "method": "independent_temperature_scaling_per_rolling_origin",
        "market": {
            "market_id": market.market_id,
            "label": market.label,
            "probability_kind": market.probability_kind,
            "outcomes": list(market.outcomes),
            "lifecycle_status": market.status,
        },
        "origin_count": len(reports),
        "total_test_sample_size": len(pooled_labels),
        "origins": reports,
        "pooled_raw_test_metrics": pooled_raw_metrics,
        "pooled_calibrated_test_metrics": pooled_calibrated_metrics,
        "pooled_calibrated_minus_raw": {
            metric: pooled_calibrated_metrics[metric] - pooled_raw_metrics[metric]
            for metric in metric_names
        },
        "origin_delta_stability": origin_deltas,
        "interpretation": (
            "Pooled metrics weight each test observation equally. Origin-level "
            "dispersion shows variation across periods; it is not a confidence interval."
        ),
        "limitations": [
            "Period timestamps are caller-supplied and do not prove point-in-time data availability.",
            "Origins from one competition or season may not represent other environments.",
            "Origin dispersion is descriptive and is not a statistical significance test.",
            "No profitability or expected-value conclusion is produced.",
        ],
    }

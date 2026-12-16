"""Train-only Platt probability calibration for the Over 2.5 market.

Calibration is fitted on a distinct chronological calibration partition after
the base model's training cutoff. This module does not inspect the protected
final test set and does not authorize forecasting or production.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from collections.abc import Sequence


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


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


def _logit(probability: float) -> float:
    clipped = min(1.0 - 1e-12, max(1e-12, probability))
    return math.log(clipped / (1.0 - clipped))


def _sigmoid(value: float) -> float:
    if value >= 0:
        z = math.exp(-min(value, 700.0))
        return 1.0 / (1.0 + z)
    z = math.exp(max(value, -700.0))
    return z / (1.0 + z)


@dataclass(frozen=True, slots=True)
class PlattCalibrationArtifact:
    market_scope: str
    model_training_fingerprint: str
    calibration_fingerprint: str
    calibration_start_utc: datetime
    calibration_cutoff_utc: datetime
    slope: float
    intercept: float
    sample_size: int
    iterations: int
    training_authorized: bool = True
    evaluation_authorized: bool = False
    forecasting_authorized: bool = False
    production_authorized: bool = False

    def calibrate(self, probability: float) -> float:
        value = _probability(probability, "probability")
        return _sigmoid(self.slope * _logit(value) + self.intercept)


def fit_over_2_5_platt_calibrator(
    *,
    labels: Sequence[int],
    probabilities: Sequence[float],
    match_ids: Sequence[str],
    kickoff_times_utc: Sequence[datetime],
    model_training_fingerprint: str,
    model_fit_cutoff_utc: datetime,
    calibration_cutoff_utc: datetime,
    training_authorized: bool = False,
    minimum_rows: int = 100,
    max_iterations: int = 100,
    tolerance: float = 1e-9,
    regularization: float = 1e-6,
) -> PlattCalibrationArtifact:
    """Fit a logistic mapping on a later calibration-only partition."""
    if training_authorized is not True:
        raise PermissionError("explicit training_authorized=True approval is required")
    if not isinstance(model_training_fingerprint, str) or len(model_training_fingerprint) != 64:
        raise ValueError("model_training_fingerprint must be a SHA-256 hex fingerprint")
    try:
        int(model_training_fingerprint, 16)
    except ValueError as exc:
        raise ValueError("model_training_fingerprint must be a SHA-256 hex fingerprint") from exc
    fit_cutoff = _utc(model_fit_cutoff_utc, "model_fit_cutoff_utc")
    calibration_cutoff = _utc(calibration_cutoff_utc, "calibration_cutoff_utc")
    if calibration_cutoff <= fit_cutoff:
        raise ValueError("calibration cutoff must be later than model fit cutoff")
    if not (len(labels) == len(probabilities) == len(match_ids) == len(kickoff_times_utc)):
        raise ValueError("labels, probabilities, match_ids and kickoff_times_utc must have equal lengths")
    if len(labels) < minimum_rows:
        raise ValueError(f"at least {minimum_rows} calibration rows are required")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 2:
        raise ValueError("minimum_rows must be an integer >= 2")
    if isinstance(max_iterations, bool) or not isinstance(max_iterations, int) or max_iterations < 1:
        raise ValueError("max_iterations must be a positive integer")
    if not math.isfinite(tolerance) or tolerance <= 0:
        raise ValueError("tolerance must be finite and positive")
    if not math.isfinite(regularization) or regularization < 0:
        raise ValueError("regularization must be finite and non-negative")

    seen: set[str] = set()
    xs: list[float] = []
    ys: list[int] = []
    times: list[datetime] = []
    previous: datetime | None = None
    for index, (label, probability, match_id, kickoff) in enumerate(
        zip(labels, probabilities, match_ids, kickoff_times_utc, strict=True)
    ):
        if isinstance(label, bool) or label not in (0, 1):
            raise ValueError(f"labels[{index}] must be 0 or 1")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in seen:
            raise ValueError("calibration match IDs must be unique and non-empty")
        seen.add(match_id)
        timestamp = _utc(kickoff, f"kickoff_times_utc[{index}]")
        if timestamp < fit_cutoff:
            raise ValueError(f"calibration match {match_id} overlaps model training")
        if timestamp >= calibration_cutoff:
            raise ValueError(f"calibration match {match_id} is not before calibration cutoff")
        if previous is not None and timestamp < previous:
            raise ValueError("calibration rows must be chronologically ordered")
        previous = timestamp
        ys.append(int(label))
        xs.append(_logit(_probability(probability, f"probabilities[{index}]")))
        times.append(timestamp)
    if len(set(ys)) != 2:
        raise ValueError("calibration partition must contain both positive and negative outcomes")

    # Newton optimisation of regularised binary logistic negative log-likelihood.
    slope, intercept = 1.0, 0.0
    iterations = 0
    for iterations in range(1, max_iterations + 1):
        g_slope = regularization * slope
        g_intercept = 0.0
        h_ss = regularization
        h_si = 0.0
        h_ii = 0.0
        for x, y in zip(xs, ys, strict=True):
            predicted = _sigmoid(slope * x + intercept)
            residual = predicted - y
            weight = predicted * (1.0 - predicted)
            g_slope += residual * x
            g_intercept += residual
            h_ss += weight * x * x
            h_si += weight * x
            h_ii += weight
        determinant = h_ss * h_ii - h_si * h_si
        if determinant <= 1e-18:
            raise ValueError("calibration optimisation is singular; provide more varied probabilities")
        delta_slope = (h_ii * g_slope - h_si * g_intercept) / determinant
        delta_intercept = (h_ss * g_intercept - h_si * g_slope) / determinant
        slope -= delta_slope
        intercept -= delta_intercept
        if not math.isfinite(slope) or not math.isfinite(intercept):
            raise ValueError("calibration optimisation produced non-finite parameters")
        if max(abs(delta_slope), abs(delta_intercept)) < tolerance:
            break

    payload = {
        "schema": "omegaplus-over25-platt-calibration-v1",
        "market_scope": "over_2_5",
        "model_training_fingerprint": model_training_fingerprint,
        "calibration_rows": [
            {"match_id": mid, "kickoff_utc": ts.isoformat(), "label": label, "raw_probability": prob}
            for mid, ts, label, prob in zip(match_ids, times, ys, probabilities, strict=True)
        ],
        "slope": slope,
        "intercept": intercept,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    fingerprint = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return PlattCalibrationArtifact(
        market_scope="over_2_5",
        model_training_fingerprint=model_training_fingerprint,
        calibration_fingerprint=fingerprint,
        calibration_start_utc=times[0],
        calibration_cutoff_utc=calibration_cutoff,
        slope=slope,
        intercept=intercept,
        sample_size=len(ys),
        iterations=iterations,
    )

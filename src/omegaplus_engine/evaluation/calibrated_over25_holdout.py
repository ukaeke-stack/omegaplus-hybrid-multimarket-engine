"""Independent chronological evaluation of a frozen Over 2.5 calibrator."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from collections.abc import Sequence

from omegaplus_engine.calibration.platt import PlattCalibrationArtifact
from omegaplus_engine.validation.metrics import binary_classification_metrics


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def evaluate_over_2_5_calibrator(
    artifact: PlattCalibrationArtifact,
    *,
    labels: Sequence[int],
    raw_probabilities: Sequence[float],
    match_ids: Sequence[str],
    kickoff_times_utc: Sequence[datetime],
    evaluation_cutoff_utc: datetime,
    minimum_rows: int = 100,
    probability_threshold: float = 0.5,
    calibration_bins: int = 10,
) -> dict:
    """Compare frozen raw and calibrated probabilities on a later untouched set."""
    if not isinstance(artifact, PlattCalibrationArtifact):
        raise ValueError("artifact must be a PlattCalibrationArtifact")
    if artifact.market_scope != "over_2_5":
        raise ValueError("only Over 2.5 calibration artifacts are supported")
    if artifact.evaluation_authorized or artifact.forecasting_authorized or artifact.production_authorized:
        raise PermissionError("calibration artifact must not carry downstream authorization")
    if not (len(labels) == len(raw_probabilities) == len(match_ids) == len(kickoff_times_utc)):
        raise ValueError("holdout arrays must have equal lengths")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 1:
        raise ValueError("minimum_rows must be a positive integer")
    if len(labels) < minimum_rows:
        raise ValueError(f"at least {minimum_rows} holdout rows are required")
    calibration_cutoff = _utc(artifact.calibration_cutoff_utc, "artifact.calibration_cutoff_utc")
    evaluation_cutoff = _utc(evaluation_cutoff_utc, "evaluation_cutoff_utc")
    if evaluation_cutoff <= calibration_cutoff:
        raise ValueError("evaluation cutoff must be later than calibration cutoff")

    seen: set[str] = set()
    previous: datetime | None = None
    raw: list[float] = []
    calibrated: list[float] = []
    ys: list[int] = []
    rows: list[dict] = []
    for index, (label, probability, match_id, kickoff) in enumerate(
        zip(labels, raw_probabilities, match_ids, kickoff_times_utc, strict=True)
    ):
        if isinstance(label, bool) or label not in (0, 1):
            raise ValueError(f"labels[{index}] must be 0 or 1")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in seen:
            raise ValueError("holdout match IDs must be unique and non-empty")
        seen.add(match_id)
        timestamp = _utc(kickoff, f"kickoff_times_utc[{index}]")
        if timestamp < calibration_cutoff:
            raise ValueError(f"holdout match {match_id} overlaps calibration data")
        if timestamp >= evaluation_cutoff:
            raise ValueError(f"holdout match {match_id} is not before evaluation cutoff")
        if previous is not None and timestamp < previous:
            raise ValueError("holdout rows must be chronologically ordered")
        previous = timestamp
        if isinstance(probability, bool):
            raise ValueError(f"raw_probabilities[{index}] must be a finite probability")
        try:
            p = float(probability)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"raw_probabilities[{index}] must be a finite probability") from exc
        if not math.isfinite(p) or not 0 <= p <= 1:
            raise ValueError(f"raw_probabilities[{index}] must be a finite probability")
        cp = artifact.calibrate(p)
        ys.append(int(label))
        raw.append(p)
        calibrated.append(cp)
        rows.append({
            "match_id": match_id,
            "kickoff_utc": timestamp.isoformat().replace("+00:00", "Z"),
            "label": int(label),
            "raw_probability": p,
            "calibrated_probability": cp,
        })

    raw_metrics = binary_classification_metrics(
        ys, raw, threshold=probability_threshold, calibration_bins=calibration_bins
    )
    calibrated_metrics = binary_classification_metrics(
        ys, calibrated, threshold=probability_threshold, calibration_bins=calibration_bins
    )
    evidence = {
        "schema": "omegaplus-over25-calibrator-holdout-v1",
        "market_scope": "over_2_5",
        "model_training_fingerprint": artifact.model_training_fingerprint,
        "calibration_fingerprint": artifact.calibration_fingerprint,
        "calibration_cutoff_utc": calibration_cutoff.isoformat().replace("+00:00", "Z"),
        "evaluation_cutoff_utc": evaluation_cutoff.isoformat().replace("+00:00", "Z"),
        "raw_metrics": raw_metrics,
        "calibrated_metrics": calibrated_metrics,
        "scored_rows": rows,
    }
    encoded = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {
        **evidence,
        "evidence_fingerprint": "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "status": "independent_calibrator_holdout_evaluation_only",
        "promotion_eligible": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "The caller must supply an untouched holdout partition not used for model or calibration fitting.",
            "A single holdout comparison is not proof of prospective stability or profitability.",
            "The evaluator does not select thresholds, refit calibration, or authorize promotion.",
        ],
    }

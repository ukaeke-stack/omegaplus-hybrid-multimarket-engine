"""Chronological holdout evaluation for the governed Over 2.5 logistic candidate.

This evaluator scores a frozen candidate only. It cannot fit, calibrate, tune,
promote, forecast, or authorize production use.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import re
from typing import Mapping, Sequence

from omegaplus_engine.models.over25_logistic import (
    Over25LogisticCandidate,
    _feature_vector,
)
from omegaplus_engine.validation.metrics import binary_classification_metrics

_SHA256 = re.compile(r"[0-9a-f]{64}")


@dataclass(frozen=True, slots=True)
class Over25LogisticHoldoutRow:
    """One fixture and its point-in-time feature snapshot for holdout scoring."""

    match_id: str
    kickoff_utc: datetime
    features_available_at_utc: datetime
    features: Mapping[str, float]
    label: int
    feature_evidence_fingerprint: str


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def evaluate_over25_logistic_holdout(
    candidate: Over25LogisticCandidate,
    holdout_rows: Sequence[Over25LogisticHoldoutRow],
    *,
    evaluation_cutoff_utc: datetime,
    minimum_rows: int = 100,
    probability_threshold: float = 0.5,
    calibration_bins: int = 10,
) -> dict:
    """Score a frozen logistic candidate on later, point-in-time-safe rows."""
    if not isinstance(candidate, Over25LogisticCandidate):
        raise ValueError("candidate must be an Over25LogisticCandidate")
    if candidate.evaluation_authorized or candidate.forecasting_authorized or candidate.production_authorized:
        raise PermissionError("candidate must not carry downstream authorization")
    fit_cutoff = _utc(candidate.fit_cutoff_utc, "candidate.fit_cutoff_utc")
    evaluation_cutoff = _utc(evaluation_cutoff_utc, "evaluation_cutoff_utc")
    if evaluation_cutoff <= fit_cutoff:
        raise ValueError("evaluation cutoff must be later than model fit cutoff")
    if not isinstance(holdout_rows, Sequence) or isinstance(holdout_rows, (str, bytes)):
        raise ValueError("holdout_rows must be a sequence")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 1:
        raise ValueError("minimum_rows must be a positive integer")
    if len(holdout_rows) < minimum_rows:
        raise ValueError(f"at least {minimum_rows} holdout rows are required")

    seen: set[str] = set()
    previous: datetime | None = None
    labels: list[int] = []
    probabilities: list[float] = []
    scored_rows: list[dict] = []
    for index, row in enumerate(holdout_rows):
        if not isinstance(row, Over25LogisticHoldoutRow):
            raise ValueError(f"holdout_rows[{index}] must be Over25LogisticHoldoutRow")
        if not isinstance(row.match_id, str) or not row.match_id.strip() or row.match_id in seen:
            raise ValueError("holdout match IDs must be unique and non-empty")
        seen.add(row.match_id)
        kickoff = _utc(row.kickoff_utc, f"holdout_rows[{index}].kickoff_utc")
        available = _utc(
            row.features_available_at_utc,
            f"holdout_rows[{index}].features_available_at_utc",
        )
        if kickoff < fit_cutoff:
            raise ValueError(f"holdout fixture {row.match_id} overlaps the training period")
        if kickoff >= evaluation_cutoff:
            raise ValueError(f"holdout fixture {row.match_id} is not before evaluation cutoff")
        if available >= kickoff:
            raise ValueError(f"feature snapshot for {row.match_id} was not available before kickoff")
        if previous is not None and kickoff < previous:
            raise ValueError("holdout rows must be chronologically ordered")
        previous = kickoff
        if isinstance(row.label, bool) or row.label not in (0, 1):
            raise ValueError(f"holdout_rows[{index}].label must be 0 or 1")
        if not isinstance(row.feature_evidence_fingerprint, str) or _SHA256.fullmatch(
            row.feature_evidence_fingerprint
        ) is None:
            raise ValueError(f"holdout_rows[{index}] requires a lowercase SHA-256 feature evidence fingerprint")
        vector = _feature_vector(row.features)
        probability = candidate.predict_probability(row.features)
        labels.append(int(row.label))
        probabilities.append(probability)
        scored_rows.append({
            "match_id": row.match_id,
            "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "features_available_at_utc": available.isoformat().replace("+00:00", "Z"),
            "features": dict(zip(candidate.feature_names, vector, strict=True)),
            "feature_evidence_fingerprint": row.feature_evidence_fingerprint,
            "outcome_over_2_5": int(row.label),
            "probability_over_2_5": probability,
        })

    metrics = binary_classification_metrics(
        labels,
        probabilities,
        threshold=probability_threshold,
        calibration_bins=calibration_bins,
    )
    evidence = {
        "evaluation_schema": "omegaplus-over25-logistic-holdout-v1",
        "market_scope": "over_2_5",
        "model_training_fingerprint": candidate.training_fingerprint,
        "training_dataset_fingerprint": candidate.dataset_fingerprint,
        "fit_cutoff_utc": fit_cutoff.isoformat().replace("+00:00", "Z"),
        "evaluation_cutoff_utc": evaluation_cutoff.isoformat().replace("+00:00", "Z"),
        "metrics": metrics,
        "scored_rows": scored_rows,
    }
    encoded = json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return {
        **evidence,
        "holdout_dataset_fingerprint": hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "evidence_fingerprint": "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        "status": "chronological_logistic_holdout_evaluation_only",
        "promotion_eligible": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "The caller must supply an untouched holdout partition and point-in-time feature snapshots.",
            "Feature evidence fingerprints identify supplied evidence but do not authenticate its source or licensing.",
            "A single holdout comparison is not proof of prospective stability or profitability.",
            "No threshold tuning, calibration fitting, model selection, forecasting, or production promotion is performed.",
        ],
    }

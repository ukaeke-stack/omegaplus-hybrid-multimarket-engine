"""Evidence-only promotion gate for strategy candidates.

The gate decides whether evidence satisfies a predeclared policy. It does not
deploy models, mutate a champion, or bypass the separate release controller.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from typing import Any


@dataclass(frozen=True, slots=True)
class PromotionGatePolicy:
    minimum_rolling_samples: int = 500
    minimum_rolling_folds: int = 5
    minimum_samples_per_fold: int = 50
    minimum_holdout_samples: int = 200
    minimum_shadow_samples: int = 100
    maximum_expected_calibration_error: float = 0.08
    maximum_segment_brier_regression: float = 0.02
    maximum_shadow_brier_regression: float = 0.01
    maximum_shadow_log_loss_regression: float = 0.02

    def __post_init__(self) -> None:
        for name in (
            "minimum_rolling_samples", "minimum_rolling_folds",
            "minimum_samples_per_fold", "minimum_holdout_samples",
            "minimum_shadow_samples",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        for name in (
            "maximum_expected_calibration_error",
            "maximum_segment_brier_regression",
            "maximum_shadow_brier_regression",
            "maximum_shadow_log_loss_regression",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be a finite non-negative number")


def _upper_interval(evidence: dict, metric: str, benchmark: str = "champion") -> float | None:
    try:
        value = evidence["paired_deltas"][benchmark][f"{metric}_delta_confidence_interval"]["upper"]
    except (KeyError, TypeError):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def _minimum_integer(value: Any, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _fingerprint(evidence: dict) -> bool:
    value = evidence.get("evidence_fingerprint")
    return isinstance(value, str) and value.startswith("sha256:") and len(value) == 71


def _forecast_ids(evidence: dict) -> set[str]:
    rows = evidence.get("forecast_rows")
    if not isinstance(rows, list):
        return set()
    values = [row.get("match_id") for row in rows if isinstance(row, dict)]
    if len(values) != len(rows) or any(not isinstance(value, str) or not value for value in values):
        return set()
    if len(values) != len(set(values)):
        return set()
    return set(values)


def _calibration_error(evidence: dict) -> float | None:
    try:
        value = evidence["metrics"]["candidate"]["calibration"]["expected_calibration_error"]
    except (KeyError, TypeError):
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return float(value)


def assess_promotion_evidence(
    rolling_evidence: dict,
    holdout_evidence: dict | None,
    shadow_evidence: dict | None,
    *,
    policy: PromotionGatePolicy = PromotionGatePolicy(),
) -> dict[str, Any]:
    """Assess pre-registered rolling, protected holdout, and shadow evidence.

    All three evidence sets must identify the same candidate and champion.
    Holdout and shadow forecast fixtures must be disjoint from rolling evaluation
    fixtures, and from one another. Training IDs recorded in rolling folds are
    also protected from being reused as holdout/shadow outcomes.
    """
    if not isinstance(policy, PromotionGatePolicy):
        raise ValueError("policy must be a PromotionGatePolicy")
    reasons: list[str] = []
    if not isinstance(rolling_evidence, dict):
        raise ValueError("rolling_evidence must be a mapping")
    candidate_id = rolling_evidence.get("candidate_id")
    champion_id = rolling_evidence.get("champion_candidate_id")
    market_id = rolling_evidence.get("market_id")
    if not all(isinstance(value, str) and value for value in (candidate_id, champion_id, market_id)):
        raise ValueError("rolling evidence must identify candidate, champion, and market")
    if not _fingerprint(rolling_evidence):
        reasons.append("rolling evidence fingerprint is missing or invalid")

    folds = rolling_evidence.get("folds")
    if not isinstance(folds, list) or len(folds) < policy.minimum_rolling_folds:
        reasons.append("rolling-origin fold count is below policy minimum")
        folds = folds if isinstance(folds, list) else []
    if not _minimum_integer(rolling_evidence.get("sample_size"), policy.minimum_rolling_samples):
        reasons.append("rolling-origin sample size is below policy minimum or invalid")
    for fold in folds:
        if not isinstance(fold, dict) or not _minimum_integer(
            fold.get("evaluation_sample_size"), policy.minimum_samples_per_fold
        ):
            reasons.append("one or more rolling-origin folds are below the minimum sample size or invalid")
            break
    if rolling_evidence.get("promotion_eligible") is not False:
        reasons.append("rolling evidence must remain explicitly research-only")

    rolling_ids = _forecast_ids(rolling_evidence)
    if not rolling_ids or len(rolling_ids) != rolling_evidence.get("sample_size"):
        reasons.append("rolling evidence fixture ledger is missing, duplicated, or inconsistent")
    training_ids: set[str] = set()
    for fold in folds:
        if isinstance(fold, dict):
            values = fold.get("training_match_ids", [])
            if not isinstance(values, list) or not values or any(not isinstance(value, str) or not value for value in values):
                reasons.append("rolling fold training fixture ledger is missing or invalid")
                continue
            training_ids.update(values)

    rolling_metrics = rolling_evidence.get("metrics", {})
    candidate_metrics = rolling_metrics.get("candidate", {}) if isinstance(rolling_metrics, dict) else {}
    champion_metrics = rolling_metrics.get("champion", {}) if isinstance(rolling_metrics, dict) else {}
    rolling_calibration = _calibration_error(rolling_evidence)
    if rolling_calibration is None or rolling_calibration > policy.maximum_expected_calibration_error:
        reasons.append("rolling candidate calibration error exceeds policy or is unavailable")
    for metric in ("brier_score", "log_loss"):
        upper = _upper_interval(rolling_evidence, metric)
        if upper is None or upper >= 0:
            reasons.append(f"rolling candidate does not demonstrate improvement in {metric} versus champion")

    candidate_segments = candidate_metrics.get("by_competition", {}) if isinstance(candidate_metrics, dict) else {}
    champion_segments = champion_metrics.get("by_competition", {}) if isinstance(champion_metrics, dict) else {}
    if not candidate_segments or set(candidate_segments) != set(champion_segments):
        reasons.append("rolling competition segment comparison is incomplete")
    else:
        for competition, candidate_segment in candidate_segments.items():
            champion_segment = champion_segments[competition]
            candidate_brier = candidate_segment.get("brier_score")
            champion_brier = champion_segment.get("brier_score")
            if not _finite_number(candidate_brier) or not _finite_number(champion_brier):
                reasons.append(f"competition segment Brier score is invalid: {competition}")
                continue
            candidate_n = candidate_segment.get("sample_size")
            champion_n = champion_segment.get("sample_size")
            if not _minimum_integer(candidate_n, 1) or candidate_n != champion_n:
                reasons.append(f"competition segment sample mismatch: {competition}")
                continue
            if candidate_n < 30:
                continue
            regression = float(candidate_brier) - float(champion_brier)
            if regression > policy.maximum_segment_brier_regression:
                reasons.append(f"competition segment Brier regression exceeds policy: {competition}")

    protected_sets: dict[str, set[str]] = {}
    for label, evidence, expected_status, minimum in (
        ("holdout", holdout_evidence, "protected_holdout_evaluation", policy.minimum_holdout_samples),
        ("shadow", shadow_evidence, "shadow_evaluation", policy.minimum_shadow_samples),
    ):
        if not isinstance(evidence, dict):
            reasons.append(f"{label} evidence is missing")
            continue
        if evidence.get("status") != expected_status:
            reasons.append(f"{label} evidence status is not {expected_status}")
        if evidence.get("candidate_id") != candidate_id or evidence.get("champion_candidate_id") != champion_id:
            reasons.append(f"{label} evidence candidate/champion identity does not match rolling evidence")
        if evidence.get("market_id") != market_id:
            reasons.append(f"{label} evidence market does not match rolling evidence")
        if not _fingerprint(evidence):
            reasons.append(f"{label} evidence fingerprint is missing or invalid")
        sample_size = evidence.get("sample_size", 0)
        if not _minimum_integer(sample_size, minimum):
            reasons.append(f"{label} sample size is below policy minimum or invalid")
        ids = _forecast_ids(evidence)
        if not ids or len(ids) != sample_size:
            reasons.append(f"{label} fixture ledger is missing, duplicated, or inconsistent")
        protected_sets[label] = ids
        calibration = _calibration_error(evidence)
        if calibration is None or calibration > policy.maximum_expected_calibration_error:
            reasons.append(f"{label} candidate calibration error exceeds policy or is unavailable")
        if label == "holdout":
            seal_id = evidence.get("holdout_seal_id")
            access_count = evidence.get("holdout_access_count")
            if not isinstance(seal_id, str) or not seal_id.strip():
                reasons.append("protected holdout seal identifier is missing")
            if access_count != 1 or isinstance(access_count, bool):
                reasons.append("protected holdout must be opened exactly once")
            for metric in ("brier_score", "log_loss"):
                upper = _upper_interval(evidence, metric)
                if upper is None or upper >= 0:
                    reasons.append(f"protected holdout does not demonstrate improvement in {metric}")
        else:
            for metric, limit in (
                ("brier_score", policy.maximum_shadow_brier_regression),
                ("log_loss", policy.maximum_shadow_log_loss_regression),
            ):
                upper = _upper_interval(evidence, metric)
                if upper is None or upper > limit:
                    reasons.append(f"shadow {metric} regression exceeds policy or is unavailable")

    holdout_ids = protected_sets.get("holdout", set())
    shadow_ids = protected_sets.get("shadow", set())
    if rolling_ids & holdout_ids or training_ids & holdout_ids:
        reasons.append("protected holdout fixtures overlap rolling evaluation or training data")
    if rolling_ids & shadow_ids or training_ids & shadow_ids:
        reasons.append("shadow fixtures overlap rolling evaluation or training data")
    if holdout_ids & shadow_ids:
        reasons.append("protected holdout and shadow fixtures overlap")

    decision = {
        "candidate_id": candidate_id,
        "champion_candidate_id": champion_id,
        "market_id": market_id,
        "eligible_for_automatic_promotion": not reasons,
        "decision": "eligible" if not reasons else "blocked",
        "reasons": reasons,
        "policy": {
            name: getattr(policy, name)
            for name in policy.__dataclass_fields__
        },
        "source_fingerprints": {
            "rolling": rolling_evidence.get("evidence_fingerprint"),
            "holdout": holdout_evidence.get("evidence_fingerprint") if isinstance(holdout_evidence, dict) else None,
            "shadow": shadow_evidence.get("evidence_fingerprint") if isinstance(shadow_evidence, dict) else None,
        },
        "status": "evidence_gate_only_no_deployment",
    }
    decision["decision_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(decision, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return decision

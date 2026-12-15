"""Validation-only, paired evaluation of the fitted Dixon-Coles Over 2.5 model.

Validation expected-goals rates must carry point-in-time provenance. The fitted
rho is compared with rho=0 using identical rates, isolating the contribution
of the Dixon-Coles low-score correction. This is not a full model-vs-market
benchmark and cannot authorize promotion or forecasting.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import math
import re
from typing import Any

from omegaplus_engine.models.dixon_coles import dixon_coles_probabilities
from omegaplus_engine.models.dixon_coles_training import ChronologicalDixonColesFit

_SHA256 = re.compile(r"[0-9a-f]{64}")


def _utc(value: object, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _rate(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite expected-goals rate")
    result = float(value)
    if not math.isfinite(result) or not 0 < result <= 100:
        raise ValueError(f"{field} must be finite and in (0, 100]")
    return result


def _fingerprint(payload: Mapping[str, Any]) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _verify_rate_provenance(row: Mapping[str, Any], kickoff: datetime, match_id: str) -> None:
    provenance = row.get("rate_provenance")
    if not isinstance(provenance, Mapping):
        raise ValueError(f"{match_id} lacks point-in-time rate_provenance")
    for key in ("availability_evidence_ref", "source_id", "source_url", "licence_reference"):
        value = provenance.get(key)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{match_id} rate provenance lacks {key}")
    available_text = provenance.get("available_at_utc")
    if not isinstance(available_text, str):
        raise ValueError(f"{match_id} rate provenance lacks available_at_utc")
    try:
        available = datetime.fromisoformat(available_text.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{match_id} rate provenance has invalid available_at_utc") from exc
    if _utc(available, f"{match_id}.available_at_utc") >= kickoff:
        raise ValueError(f"{match_id} expected-goals inputs were not available before kickoff")


def evaluate_dixon_coles_validation(
    fit: ChronologicalDixonColesFit,
    validation_rows: Sequence[Mapping[str, Any]],
    *,
    training_match_ids: Sequence[str],
    validation_dataset_fingerprint: str,
    minimum_sample_size: int = 100,
) -> dict[str, Any]:
    """Score the fitted rho against the rho=0 baseline on a disjoint later split.

    Row schema: match_id, kickoff_utc, home_goals, away_goals,
    home_expected_goals, away_expected_goals, rate_provenance.
    """
    if not isinstance(fit, ChronologicalDixonColesFit):
        raise ValueError("fit must be a MODEL-07 ChronologicalDixonColesFit")
    if fit.training_authorized is not True or fit.evaluation_authorized:
        raise PermissionError("fit is not eligible for validation-only evaluation")
    if fit.forecasting_authorized or fit.production_authorized:
        raise ValueError("fit contains unexpected downstream authorization")
    if not isinstance(validation_dataset_fingerprint, str) or not _SHA256.fullmatch(validation_dataset_fingerprint):
        raise ValueError("validation_dataset_fingerprint must be lowercase SHA-256")
    if isinstance(minimum_sample_size, bool) or not isinstance(minimum_sample_size, int) or minimum_sample_size < 2:
        raise ValueError("minimum_sample_size must be an integer >= 2")
    if not isinstance(training_match_ids, Sequence) or isinstance(training_match_ids, (str, bytes)):
        raise ValueError("training_match_ids must be a sequence")
    train_ids = set()
    for item in training_match_ids:
        if not isinstance(item, str) or not item.strip() or item in train_ids:
            raise ValueError("training_match_ids must contain unique non-empty strings")
        train_ids.add(item)
    if not isinstance(validation_rows, Sequence) or isinstance(validation_rows, (str, bytes)):
        raise ValueError("validation_rows must be a sequence")
    if len(validation_rows) < minimum_sample_size:
        raise ValueError("validation set is below minimum_sample_size")

    cutoff = _utc(fit.fit.fit_cutoff_utc, "fit cutoff")
    seen: set[str] = set()
    scored = []
    for index, row in enumerate(validation_rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"validation_rows[{index}] must be a mapping")
        match_id = row.get("match_id")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in seen:
            raise ValueError(f"validation_rows[{index}] has missing or duplicate match_id")
        if match_id in train_ids:
            raise ValueError(f"validation match {match_id} overlaps training IDs")
        seen.add(match_id)
        kickoff = _utc(row.get("kickoff_utc"), f"{match_id}.kickoff_utc")
        if kickoff < cutoff:
            raise ValueError(f"validation match {match_id} is not on/after fit cutoff")
        _verify_rate_provenance(row, kickoff, match_id)

        home_goals, away_goals = row.get("home_goals"), row.get("away_goals")
        for value, field in ((home_goals, "home_goals"), (away_goals, "away_goals")):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{match_id}.{field} must be a non-negative integer")
        outcome = int(home_goals + away_goals >= 3)
        home_xg = _rate(row.get("home_expected_goals"), f"{match_id}.home_expected_goals")
        away_xg = _rate(row.get("away_expected_goals"), f"{match_id}.away_expected_goals")

        candidate = dixon_coles_probabilities(home_xg, away_xg, fit.fit.rho)["probabilities"]["over_2_5"]
        baseline = dixon_coles_probabilities(home_xg, away_xg, 0.0)["probabilities"]["over_2_5"]
        candidate = min(1.0, max(0.0, float(candidate)))
        baseline = min(1.0, max(0.0, float(baseline)))
        epsilon = 1e-15
        scored.append({
            "match_id": match_id,
            "kickoff_utc": kickoff.isoformat(),
            "outcome_over_2_5": outcome,
            "candidate_probability": candidate,
            "baseline_probability": baseline,
            "candidate_brier": (candidate - outcome) ** 2,
            "baseline_brier": (baseline - outcome) ** 2,
            "candidate_log_loss": -math.log(max(epsilon, candidate if outcome else 1.0 - candidate)),
            "baseline_log_loss": -math.log(max(epsilon, baseline if outcome else 1.0 - baseline)),
        })

    n = len(scored)
    candidate_brier = sum(r["candidate_brier"] for r in scored) / n
    baseline_brier = sum(r["baseline_brier"] for r in scored) / n
    candidate_log = sum(r["candidate_log_loss"] for r in scored) / n
    baseline_log = sum(r["baseline_log_loss"] for r in scored) / n
    bins = []
    for lower in (i / 10 for i in range(10)):
        upper = lower + 0.1
        members = [r for r in scored if lower <= r["candidate_probability"] < upper or (upper == 1.0 and r["candidate_probability"] == 1.0)]
        if members:
            bins.append({
                "lower_bound": lower,
                "upper_bound": upper,
                "count": len(members),
                "mean_predicted_probability": sum(r["candidate_probability"] for r in members) / len(members),
                "observed_frequency": sum(r["outcome_over_2_5"] for r in members) / len(members),
            })

    payload = {
        "evaluation_schema": "omegaplus-dixon-coles-validation-v1",
        "market_id": "over_2_5",
        "fit_dataset_fingerprint": fit.dataset_fingerprint,
        "readiness_audit_fingerprint": fit.readiness_audit_fingerprint,
        "validation_dataset_fingerprint": validation_dataset_fingerprint,
        "fit_cutoff_utc": cutoff.isoformat(),
        "sample_size": n,
        "candidate": {"rho": fit.fit.rho, "brier_score": candidate_brier, "log_loss": candidate_log},
        "baseline": {"rho": 0.0, "brier_score": baseline_brier, "log_loss": baseline_log},
        "improvement": {
            "brier_score_reduction": baseline_brier - candidate_brier,
            "log_loss_reduction": baseline_log - candidate_log,
        },
        "calibration_bins": bins,
        "scored_rows": scored,
        "training_validation_overlap": False,
        "test_partition_accessed": False,
        "promotion_eligible": False,
    }
    return {
        **payload,
        "evidence_fingerprint": _fingerprint(payload),
        "status": "validation_evaluation_only",
        "limitations": [
            "The comparison isolates rho correction using identical externally supplied point-in-time expected-goals rates.",
            "It does not compare against bookmaker odds or a market-implied baseline.",
            "Calibration bins are descriptive and are not a formal calibration test.",
            "No confidence interval, model selection, forecasting, or production authorization is provided.",
            "A separate untouched test set and independent review are required before promotion.",
        ],
    }

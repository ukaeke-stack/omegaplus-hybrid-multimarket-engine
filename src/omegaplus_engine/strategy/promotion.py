"""Fail-closed research-to-validation promotion assessment.

This module produces an eligibility assessment only. It never changes a live
champion or deploys a candidate. Evidence provenance must be independently
verified by the caller; booleans and fingerprints here are declarations, not
cryptographic attestations.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Mapping


def _aware(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _fingerprint(value: str, name: str) -> str:
    if not isinstance(value, str) or not value.startswith("sha256:") or len(value) != 71:
        raise ValueError(f"{name} must be a sha256 fingerprint")
    try:
        int(value[7:], 16)
    except ValueError as exc:
        raise ValueError(f"{name} must be a sha256 fingerprint") from exc
    return value


def _probability(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1:
        raise ValueError(f"{name} must be finite and within [0, 1]")
    return float(value)


@dataclass(frozen=True, slots=True)
class PromotionPolicy:
    """Explicit thresholds; no implicit defaults are safe for promotion decisions."""

    minimum_holdout_samples: int
    minimum_shadow_settled_samples: int
    minimum_shadow_duration_days: int
    minimum_competitions: int
    minimum_samples_per_competition: int
    maximum_holdout_ece: float
    maximum_holdout_mce: float
    maximum_shadow_ece: float
    maximum_shadow_mce: float
    maximum_competition_brier_degradation: float
    minimum_familywise_confidence_level: float
    policy_version: str = "unversioned"
    maximum_shadow_brier_delta_ci_upper: float = 0.02
    maximum_shadow_log_loss_delta_ci_upper: float = 0.02

    def __post_init__(self) -> None:
        if not isinstance(self.policy_version, str) or not self.policy_version.strip():
            raise ValueError("policy_version must be non-empty")
        for name in (
            "minimum_holdout_samples", "minimum_shadow_settled_samples",
            "minimum_shadow_duration_days", "minimum_competitions",
            "minimum_samples_per_competition",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        for name in (
            "maximum_holdout_ece", "maximum_holdout_mce",
            "maximum_shadow_ece", "maximum_shadow_mce",
            "maximum_competition_brier_degradation",
        ):
            _probability(getattr(self, name), name)
        for name in ("maximum_shadow_brier_delta_ci_upper", "maximum_shadow_log_loss_delta_ci_upper"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{name} must be a finite non-negative number")
        level = self.minimum_familywise_confidence_level
        if isinstance(level, bool) or not isinstance(level, (int, float)) or not 0.5 < level < 1:
            raise ValueError("minimum_familywise_confidence_level must be between 0.5 and 1")


@dataclass(frozen=True, slots=True)
class IndependentValidationEvidence:
    """Paired candidate-versus-benchmark evidence from a sealed holdout."""

    candidate_id: str
    candidate_artifact_fingerprint: str
    market_id: str
    benchmark_id: str
    research_dataset_fingerprint: str
    protected_dataset_fingerprint: str
    evidence_fingerprint: str
    sample_size: int
    candidate_brier_delta_ci_upper: float
    candidate_log_loss_delta_ci_upper: float
    familywise_confidence_level: float
    expected_calibration_error: float
    maximum_calibration_error: float
    competition_metrics: Mapping[str, Mapping[str, float | int]]
    candidate_frozen_at_utc: datetime
    evaluated_at_utc: datetime
    protected_holdout: bool

    def __post_init__(self) -> None:
        for name in ("candidate_id", "market_id", "benchmark_id"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f"{name} must be non-empty")
        _fingerprint(self.candidate_artifact_fingerprint, "candidate_artifact_fingerprint")
        _fingerprint(self.research_dataset_fingerprint, "research_dataset_fingerprint")
        _fingerprint(self.protected_dataset_fingerprint, "protected_dataset_fingerprint")
        _fingerprint(self.evidence_fingerprint, "evidence_fingerprint")
        if self.research_dataset_fingerprint == self.protected_dataset_fingerprint:
            raise ValueError("protected holdout dataset must be distinct from research dataset")
        if isinstance(self.sample_size, bool) or not isinstance(self.sample_size, int) or self.sample_size < 1:
            raise ValueError("sample_size must be a positive integer")
        for name in (
            "candidate_brier_delta_ci_upper", "candidate_log_loss_delta_ci_upper",
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{name} must be finite")
        level = self.familywise_confidence_level
        if isinstance(level, bool) or not isinstance(level, (int, float)) or not 0.5 < level < 1:
            raise ValueError("familywise_confidence_level must be between 0.5 and 1")
        _probability(self.expected_calibration_error, "expected_calibration_error")
        _probability(self.maximum_calibration_error, "maximum_calibration_error")
        for name in ("candidate_brier_delta_ci_upper", "candidate_log_loss_delta_ci_upper"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
                raise ValueError(f"{name} must be finite")
        confidence = self.familywise_confidence_level
        if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0.5 < confidence < 1:
            raise ValueError("familywise_confidence_level must be between 0.5 and 1")
        frozen = _aware(self.candidate_frozen_at_utc, "candidate_frozen_at_utc")
        evaluated = _aware(self.evaluated_at_utc, "evaluated_at_utc")
        if evaluated < frozen:
            raise ValueError("holdout evaluation cannot precede candidate freeze")
        if not isinstance(self.protected_holdout, bool):
            raise ValueError("protected_holdout must be boolean")
        normalized = {}
        for competition, metrics in self.competition_metrics.items():
            if not isinstance(competition, str) or not competition.strip():
                raise ValueError("competition names must be non-empty")
            if not isinstance(metrics, Mapping):
                raise ValueError("competition metrics must be mappings")
            size = metrics.get("sample_size")
            delta = metrics.get("brier_score_delta")
            if isinstance(size, bool) or not isinstance(size, int) or size < 1:
                raise ValueError("competition sample_size must be a positive integer")
            if isinstance(delta, bool) or not isinstance(delta, (int, float)) or not math.isfinite(delta):
                raise ValueError("competition brier_score_delta must be finite")
            normalized[competition] = {"sample_size": size, "brier_score_delta": float(delta)}
        object.__setattr__(self, "competition_metrics", normalized)


@dataclass(frozen=True, slots=True)
class ProspectiveShadowEvidence:
    """Immutable, prospective shadow-run summary for a frozen candidate."""

    candidate_id: str
    candidate_artifact_fingerprint: str
    market_id: str
    benchmark_id: str
    evidence_fingerprint: str
    forecast_dataset_fingerprint: str
    research_dataset_fingerprint: str
    forecast_count: int
    settled_count: int
    expected_calibration_error: float
    maximum_calibration_error: float
    candidate_brier_delta_ci_upper: float
    candidate_log_loss_delta_ci_upper: float
    familywise_confidence_level: float
    candidate_frozen_at_utc: datetime
    first_forecast_at_utc: datetime
    last_settled_at_utc: datetime
    prospective: bool
    immutable: bool

    def __post_init__(self) -> None:
        for name in ("candidate_id", "market_id", "benchmark_id"):
            if not isinstance(getattr(self, name), str) or not getattr(self, name).strip():
                raise ValueError(f"{name} must be non-empty")
        for name in ("candidate_artifact_fingerprint", "evidence_fingerprint", "forecast_dataset_fingerprint", "research_dataset_fingerprint"):
            _fingerprint(getattr(self, name), name)
        if self.forecast_dataset_fingerprint == self.research_dataset_fingerprint:
            raise ValueError("shadow forecast dataset must be distinct from research dataset")
        for name in ("forecast_count", "settled_count"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer")
        if self.settled_count > self.forecast_count:
            raise ValueError("settled_count cannot exceed forecast_count")
        _probability(self.expected_calibration_error, "expected_calibration_error")
        _probability(self.maximum_calibration_error, "maximum_calibration_error")
        frozen = _aware(self.candidate_frozen_at_utc, "candidate_frozen_at_utc")
        first = _aware(self.first_forecast_at_utc, "first_forecast_at_utc")
        last = _aware(self.last_settled_at_utc, "last_settled_at_utc")
        if first < frozen or last < first:
            raise ValueError("shadow forecasts must be prospective and chronologically ordered")
        if not isinstance(self.prospective, bool) or not isinstance(self.immutable, bool):
            raise ValueError("prospective and immutable must be boolean")


def assess_promotion_eligibility(
    candidate_id: str,
    research_evidence: Mapping,
    holdout: IndependentValidationEvidence,
    shadow: ProspectiveShadowEvidence,
    policy: PromotionPolicy,
) -> dict:
    """Return fail-closed eligibility reasons; never authorize deployment."""
    if not isinstance(candidate_id, str) or not candidate_id.strip():
        raise ValueError("candidate_id must be non-empty")
    if not isinstance(research_evidence, Mapping) or not isinstance(policy, PromotionPolicy):
        raise ValueError("research_evidence and policy must have supported types")
    if not isinstance(holdout, IndependentValidationEvidence) or not isinstance(shadow, ProspectiveShadowEvidence):
        raise ValueError("independent holdout and shadow evidence are required")

    reasons: list[str] = []
    ranking = research_evidence.get("ranking", [])
    if not isinstance(ranking, (list, tuple)) or not ranking:
        reasons.append("research_ranking_missing_or_invalid")
        ranking = []
    valid_rows = [row for row in ranking if isinstance(row, Mapping)]
    if len(valid_rows) != len(ranking):
        reasons.append("research_ranking_contains_invalid_rows")
    ranked_ids = [row.get("candidate_id") for row in valid_rows]
    ranks = [row.get("rank") for row in valid_rows]
    ranked_ids_valid = all(isinstance(value, str) and value.strip() for value in ranked_ids)
    if not ranked_ids_valid or len(set(ranked_ids)) != len(ranked_ids):
        reasons.append("research_ranking_candidate_ids_must_be_unique")
    ranks_valid = all(
        not isinstance(value, bool) and isinstance(value, int) and value >= 1
        for value in ranks
    )
    if (not ranks_valid or len(set(ranks)) != len(ranks)
            or sorted(ranks) != list(range(1, len(ranks) + 1))):
        reasons.append("research_ranking_positions_must_be_unique_and_contiguous")
    candidate_rows = [row for row in valid_rows if row.get("candidate_id") == candidate_id]
    if not candidate_rows:
        reasons.append("candidate_not_present_in_research_ranking")
    elif len(candidate_rows) != 1:
        reasons.append("candidate_must_appear_once_in_research_ranking")
    else:
        research_row = candidate_rows[0]
        if research_row.get("rank") != 1:
            reasons.append("candidate_not_top_ranked_research_strategy")
        if research_row.get("beats_benchmark_on_both_metrics_with_adjusted_intervals") is not True:
            reasons.append("research_did_not_demonstrate_adjusted_improvement_on_both_metrics")
        research_confidence = research_row.get("familywise_adjusted_confidence_level")
        if (isinstance(research_confidence, bool)
                or not isinstance(research_confidence, (int, float))
                or not math.isfinite(research_confidence)
                or research_confidence < policy.minimum_familywise_confidence_level):
            reasons.append("research_familywise_confidence_below_policy")
    declared_ids = research_evidence.get("candidate_ids")
    declared_ids_valid = (
        isinstance(declared_ids, (list, tuple))
        and all(isinstance(value, str) and value.strip() for value in declared_ids)
    )
    if (not declared_ids_valid or len(set(declared_ids)) != len(declared_ids)
            or not ranked_ids_valid or set(declared_ids) != set(ranked_ids)):
        reasons.append("research_candidate_manifest_does_not_match_ranking")
    research_market = research_evidence.get("market_id")
    if not isinstance(research_market, str) or not research_market.strip():
        reasons.append("research_market_identity_missing")
    elif holdout.market_id != research_market or shadow.market_id != research_market:
        reasons.append("market_identity_mismatch_across_research_holdout_and_shadow")
    research_artifact = research_evidence.get("candidate_artifact_fingerprint")
    try:
        _fingerprint(research_artifact, "candidate_artifact_fingerprint")
    except ValueError:
        reasons.append("research_candidate_artifact_fingerprint_missing_or_invalid")
    if (holdout.candidate_artifact_fingerprint != research_artifact
            or shadow.candidate_artifact_fingerprint != research_artifact):
        reasons.append("candidate_artifact_identity_mismatch_across_evidence")
    if research_evidence.get("promotion_eligible") is not False:
        reasons.append("research_stage_must_not_authorize_promotion")
    try:
        _fingerprint(research_evidence.get("evidence_fingerprint"), "research_evidence_fingerprint")
    except ValueError:
        reasons.append("research_evidence_fingerprint_missing_or_invalid")
    if holdout.candidate_id != candidate_id or shadow.candidate_id != candidate_id:
        reasons.append("candidate_identity_mismatch")
    if holdout.benchmark_id != shadow.benchmark_id:
        reasons.append("benchmark_identity_mismatch")
    if not holdout.protected_holdout:
        reasons.append("holdout_not_marked_protected")
    if holdout.candidate_frozen_at_utc != shadow.candidate_frozen_at_utc:
        reasons.append("holdout_and_shadow_candidate_versions_must_match")
    if holdout.familywise_confidence_level < policy.minimum_familywise_confidence_level:
        reasons.append("holdout_familywise_confidence_below_policy")
    if holdout.sample_size < policy.minimum_holdout_samples:
        reasons.append("insufficient_protected_holdout_samples")
    if holdout.candidate_brier_delta_ci_upper >= 0 or holdout.candidate_log_loss_delta_ci_upper >= 0:
        reasons.append("holdout_does_not_show_adjusted_improvement_on_both_metrics")
    if holdout.expected_calibration_error > policy.maximum_holdout_ece:
        reasons.append("holdout_ece_exceeds_policy")
    if holdout.maximum_calibration_error > policy.maximum_holdout_mce:
        reasons.append("holdout_mce_exceeds_policy")

    qualifying_competitions = [
        values for values in holdout.competition_metrics.values()
        if values["sample_size"] >= policy.minimum_samples_per_competition
    ]
    if len(qualifying_competitions) < policy.minimum_competitions:
        reasons.append("insufficient_competition_coverage")
    if any(values["brier_score_delta"] > policy.maximum_competition_brier_degradation
           for values in qualifying_competitions):
        reasons.append("competition_segment_degradation_exceeds_policy")

    if shadow.forecast_dataset_fingerprint == holdout.protected_dataset_fingerprint:
        reasons.append("shadow_and_protected_holdout_must_be_independent")
    if not shadow.prospective:
        reasons.append("shadow_evidence_not_prospective")
    if not shadow.immutable:
        reasons.append("shadow_evidence_not_immutable")
    if shadow.settled_count < policy.minimum_shadow_settled_samples:
        reasons.append("insufficient_settled_shadow_samples")
    duration = (_aware(shadow.last_settled_at_utc, "last_settled_at_utc")
                - _aware(shadow.first_forecast_at_utc, "first_forecast_at_utc")).total_seconds() / 86400
    if duration < policy.minimum_shadow_duration_days:
        reasons.append("insufficient_shadow_duration")
    if shadow.expected_calibration_error > policy.maximum_shadow_ece:
        reasons.append("shadow_ece_exceeds_policy")
    if shadow.maximum_calibration_error > policy.maximum_shadow_mce:
        reasons.append("shadow_mce_exceeds_policy")
    if shadow.familywise_confidence_level < policy.minimum_familywise_confidence_level:
        reasons.append("shadow_familywise_confidence_below_policy")
    if shadow.candidate_brier_delta_ci_upper > policy.maximum_shadow_brier_delta_ci_upper:
        reasons.append("shadow_brier_degradation_exceeds_policy")
    if shadow.candidate_log_loss_delta_ci_upper > policy.maximum_shadow_log_loss_delta_ci_upper:
        reasons.append("shadow_log_loss_degradation_exceeds_policy")

    payload = {
        "candidate_id": candidate_id,
        "eligible_for_human_promotion_review": not reasons,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "reasons": reasons,
        "holdout_evidence_fingerprint": holdout.evidence_fingerprint,
        "shadow_evidence_fingerprint": shadow.evidence_fingerprint,
        "policy": {
            name: getattr(policy, name)
            for name in policy.__dataclass_fields__
        },
    }
    payload["assessment_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return payload

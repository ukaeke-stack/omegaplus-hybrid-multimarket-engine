from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.promotion import (
    IndependentValidationEvidence,
    PromotionPolicy,
    ProspectiveShadowEvidence,
    assess_promotion_eligibility,
)

UTC = timezone.utc
FROZEN = datetime(2025, 1, 1, tzinfo=UTC)
CANDIDATE = "strategy_candidate_a"
BENCHMARK = "champion_v1"
MARKET = "over_2_5_goals"
ARTIFACT_FP = "sha256:" + "7" * 64
RESEARCH_FP = "sha256:" + "1" * 64
HOLDOUT_FP = "sha256:" + "2" * 64
SHADOW_FP = "sha256:" + "3" * 64
RESEARCH_EVIDENCE_FP = "sha256:" + "4" * 64
HOLDOUT_EVIDENCE_FP = "sha256:" + "5" * 64
SHADOW_EVIDENCE_FP = "sha256:" + "6" * 64


def policy():
    return PromotionPolicy(
        minimum_holdout_samples=500,
        minimum_shadow_settled_samples=300,
        minimum_shadow_duration_days=30,
        minimum_competitions=2,
        minimum_samples_per_competition=50,
        maximum_holdout_ece=0.05,
        maximum_holdout_mce=0.12,
        maximum_shadow_ece=0.06,
        maximum_shadow_mce=0.15,
        maximum_competition_brier_degradation=0.02,
        minimum_familywise_confidence_level=0.99,
    )


def holdout(**overrides):
    values = dict(
        candidate_id=CANDIDATE,
        candidate_artifact_fingerprint=ARTIFACT_FP,
        market_id=MARKET,
        benchmark_id=BENCHMARK,
        research_dataset_fingerprint=RESEARCH_FP,
        protected_dataset_fingerprint=HOLDOUT_FP,
        evidence_fingerprint=HOLDOUT_EVIDENCE_FP,
        sample_size=600,
        candidate_brier_delta_ci_upper=-0.01,
        candidate_log_loss_delta_ci_upper=-0.005,
        familywise_confidence_level=0.995,
        expected_calibration_error=0.03,
        maximum_calibration_error=0.08,
        competition_metrics={
            "League A": {"sample_size": 250, "brier_score_delta": -0.01},
            "League B": {"sample_size": 180, "brier_score_delta": 0.01},
        },
        candidate_frozen_at_utc=FROZEN,
        evaluated_at_utc=FROZEN + timedelta(days=60),
        protected_holdout=True,
    )
    values.update(overrides)
    return IndependentValidationEvidence(**values)


def shadow(**overrides):
    values = dict(
        candidate_id=CANDIDATE,
        candidate_artifact_fingerprint=ARTIFACT_FP,
        market_id=MARKET,
        benchmark_id=BENCHMARK,
        evidence_fingerprint=SHADOW_EVIDENCE_FP,
        forecast_dataset_fingerprint=SHADOW_FP,
        research_dataset_fingerprint=RESEARCH_FP,
        forecast_count=400,
        settled_count=350,
        expected_calibration_error=0.04,
        maximum_calibration_error=0.10,
        candidate_brier_delta_ci_upper=-0.01,
        candidate_log_loss_delta_ci_upper=-0.01,
        familywise_confidence_level=0.995,
        candidate_frozen_at_utc=FROZEN,
        first_forecast_at_utc=FROZEN + timedelta(days=1),
        last_settled_at_utc=FROZEN + timedelta(days=45),
        prospective=True,
        immutable=True,
    )
    values.update(overrides)
    return ProspectiveShadowEvidence(**values)


def research():
    return {
        "market_id": MARKET,
        "candidate_artifact_fingerprint": ARTIFACT_FP,
        "candidate_ids": [CANDIDATE],
        "ranking": [{
            "candidate_id": CANDIDATE,
            "rank": 1,
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": True,
            "familywise_adjusted_confidence_level": 0.995,
        }],
        "evidence_fingerprint": RESEARCH_EVIDENCE_FP,
        "promotion_eligible": False,
    }


def test_complete_independent_evidence_only_qualifies_for_human_review():
    result = assess_promotion_eligibility(CANDIDATE, research(), holdout(), shadow(), policy())
    assert result["eligible_for_human_promotion_review"] is True
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["reasons"] == []
    assert result["assessment_fingerprint"].startswith("sha256:")


def test_missing_or_weak_evidence_fails_closed_with_specific_reasons():
    result = assess_promotion_eligibility(
        CANDIDATE,
        {"ranking": [], "promotion_eligible": True},
        holdout(sample_size=20, candidate_brier_delta_ci_upper=0.01,
                expected_calibration_error=0.2, protected_holdout=False,
                familywise_confidence_level=0.90),
        shadow(settled_count=5, prospective=False, immutable=False,
               last_settled_at_utc=FROZEN + timedelta(days=2),
               expected_calibration_error=0.2),
        policy(),
    )
    assert result["eligible_for_human_promotion_review"] is False
    assert result["deployment_authorized"] is False
    assert "candidate_not_present_in_research_ranking" in result["reasons"]
    assert "research_stage_must_not_authorize_promotion" in result["reasons"]
    assert "holdout_does_not_show_adjusted_improvement_on_both_metrics" in result["reasons"]
    assert "insufficient_shadow_duration" in result["reasons"]


def test_holdout_and_shadow_must_be_independent_and_use_same_frozen_candidate():
    with pytest.raises(ValueError, match="distinct from research dataset"):
        holdout(protected_dataset_fingerprint=RESEARCH_FP)
    result = assess_promotion_eligibility(
        CANDIDATE, research(), holdout(),
        shadow(forecast_dataset_fingerprint=HOLDOUT_FP,
               candidate_frozen_at_utc=FROZEN + timedelta(days=1)),
        policy(),
    )
    assert "holdout_and_shadow_candidate_versions_must_match" in result["reasons"]
    assert "shadow_and_protected_holdout_must_be_independent" in result["reasons"]


def test_invalid_policy_thresholds_are_rejected():
    with pytest.raises(ValueError, match="minimum_familywise_confidence_level"):
        PromotionPolicy(
            minimum_holdout_samples=1,
            minimum_shadow_settled_samples=1,
            minimum_shadow_duration_days=1,
            minimum_competitions=1,
            minimum_samples_per_competition=1,
            maximum_holdout_ece=0.1,
            maximum_holdout_mce=0.1,
            maximum_shadow_ece=0.1,
            maximum_shadow_mce=0.1,
            maximum_competition_brier_degradation=0.1,
            minimum_familywise_confidence_level=1.0,
        )



def test_candidate_rank_alone_cannot_bypass_failed_research_comparison():
    weak_research = research()
    weak_research["ranking"][0]["beats_benchmark_on_both_metrics_with_adjusted_intervals"] = False
    result = assess_promotion_eligibility(CANDIDATE, weak_research, holdout(), shadow(), policy())
    assert result["eligible_for_human_promotion_review"] is False
    assert "research_did_not_demonstrate_adjusted_improvement_on_both_metrics" in result["reasons"]


def test_research_confidence_must_meet_the_promotion_policy():
    weak_research = research()
    weak_research["ranking"][0]["familywise_adjusted_confidence_level"] = 0.95
    result = assess_promotion_eligibility(CANDIDATE, weak_research, holdout(), shadow(), policy())
    assert result["eligible_for_human_promotion_review"] is False
    assert "research_familywise_confidence_below_policy" in result["reasons"]



def test_only_top_ranked_candidate_can_reach_human_review():
    research_data = research()
    research_data["candidate_ids"] = [CANDIDATE, "strategy_candidate_b"]
    research_data["ranking"].append({
        "candidate_id": "strategy_candidate_b", "rank": 2,
        "beats_benchmark_on_both_metrics_with_adjusted_intervals": True,
        "familywise_adjusted_confidence_level": 0.995,
    })
    research_data["ranking"][0]["rank"] = 2
    research_data["ranking"][1]["rank"] = 1
    result = assess_promotion_eligibility(CANDIDATE, research_data, holdout(), shadow(), policy())
    assert result["eligible_for_human_promotion_review"] is False
    assert "candidate_not_top_ranked_research_strategy" in result["reasons"]


def test_duplicate_research_ranks_fail_closed():
    research_data = research()
    research_data["candidate_ids"] = [CANDIDATE, "strategy_candidate_b"]
    research_data["ranking"].append({
        "candidate_id": "strategy_candidate_b", "rank": 1,
        "beats_benchmark_on_both_metrics_with_adjusted_intervals": True,
        "familywise_adjusted_confidence_level": 0.995,
    })
    result = assess_promotion_eligibility(CANDIDATE, research_data, holdout(), shadow(), policy())
    assert result["eligible_for_human_promotion_review"] is False
    assert "research_ranking_positions_must_be_unique_and_contiguous" in result["reasons"]


def test_market_identity_must_match_research_holdout_and_shadow():
    result = assess_promotion_eligibility(
        CANDIDATE, research(), holdout(market_id="match_winner"), shadow(), policy()
    )
    assert result["eligible_for_human_promotion_review"] is False
    assert "market_identity_mismatch_across_research_holdout_and_shadow" in result["reasons"]


def test_malformed_ranking_values_fail_closed_without_type_errors():
    research_data = research()
    research_data["ranking"] = [{"candidate_id": [CANDIDATE], "rank": [1]}]
    research_data["candidate_ids"] = [[CANDIDATE]]
    result = assess_promotion_eligibility(CANDIDATE, research_data, holdout(), shadow(), policy())
    assert result["eligible_for_human_promotion_review"] is False
    assert "research_ranking_candidate_ids_must_be_unique" in result["reasons"]
    assert "research_ranking_positions_must_be_unique_and_contiguous" in result["reasons"]
    assert "research_candidate_manifest_does_not_match_ranking" in result["reasons"]



def test_candidate_artifact_hash_must_match_across_research_holdout_and_shadow():
    result = assess_promotion_eligibility(
        CANDIDATE, research(), holdout(), shadow(candidate_artifact_fingerprint="sha256:" + "8" * 64), policy()
    )
    assert result["eligible_for_human_promotion_review"] is False
    assert "candidate_artifact_identity_mismatch_across_evidence" in result["reasons"]


def test_missing_research_candidate_artifact_hash_fails_closed():
    research_data = research()
    research_data.pop("candidate_artifact_fingerprint")
    result = assess_promotion_eligibility(CANDIDATE, research_data, holdout(), shadow(), policy())
    assert result["eligible_for_human_promotion_review"] is False
    assert "research_candidate_artifact_fingerprint_missing_or_invalid" in result["reasons"]



def test_prospective_shadow_degradation_blocks_promotion_despite_good_holdout():
    degraded = replace(
        shadow(),
        candidate_brier_delta_ci_upper=0.08,
        candidate_log_loss_delta_ci_upper=0.12,
    )
    result = assess_promotion_eligibility(CANDIDATE, research(), holdout(), degraded, policy())
    assert result["eligible_for_human_promotion_review"] is False
    assert "shadow_brier_degradation_exceeds_policy" in result["reasons"]
    assert "shadow_log_loss_degradation_exceeds_policy" in result["reasons"]


def test_prospective_shadow_confidence_must_meet_familywise_policy():
    weak_confidence = replace(shadow(), familywise_confidence_level=0.95)
    result = assess_promotion_eligibility(CANDIDATE, research(), holdout(), weak_confidence, policy())
    assert result["eligible_for_human_promotion_review"] is False
    assert "shadow_familywise_confidence_below_policy" in result["reasons"]

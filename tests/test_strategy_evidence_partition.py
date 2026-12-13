from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.evidence_partition import (
    FixturePartitionManifest,
    assess_promotion_eligibility_with_partitions,
)
from omegaplus_engine.strategy.promotion import (
    IndependentValidationEvidence,
    PromotionPolicy,
    ProspectiveShadowEvidence,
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
        candidate_id=CANDIDATE, candidate_artifact_fingerprint=ARTIFACT_FP, market_id=MARKET, benchmark_id=BENCHMARK,
        research_dataset_fingerprint=RESEARCH_FP,
        protected_dataset_fingerprint=HOLDOUT_FP,
        evidence_fingerprint="sha256:" + "5" * 64,
        sample_size=600, candidate_brier_delta_ci_upper=-0.01,
        candidate_log_loss_delta_ci_upper=-0.005,
        familywise_confidence_level=0.995,
        expected_calibration_error=0.03, maximum_calibration_error=0.08,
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
        candidate_id=CANDIDATE, candidate_artifact_fingerprint=ARTIFACT_FP, market_id=MARKET, benchmark_id=BENCHMARK,
        evidence_fingerprint="sha256:" + "6" * 64,
        forecast_dataset_fingerprint=SHADOW_FP,
        research_dataset_fingerprint=RESEARCH_FP,
        forecast_count=400, settled_count=350,
        expected_calibration_error=0.04, maximum_calibration_error=0.10,
        candidate_frozen_at_utc=FROZEN,
        first_forecast_at_utc=FROZEN + timedelta(days=1),
        last_settled_at_utc=FROZEN + timedelta(days=45),
        prospective=True, immutable=True,
    )
    values.update(overrides)
    return ProspectiveShadowEvidence(**values)


def research():
    return {
        "market_id": MARKET,
        "candidate_artifact_fingerprint": ARTIFACT_FP,
        "candidate_ids": [CANDIDATE],
        "ranking": [{
            "candidate_id": CANDIDATE, "rank": 1,
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": True,
            "familywise_adjusted_confidence_level": 0.995,
        }],
        "evidence_fingerprint": "sha256:" + "4" * 64,
        "promotion_eligible": False,
    }


def partitions():
    return FixturePartitionManifest(
        research_training_ids=tuple(f"research-{i}" for i in range(800)),
        protected_holdout_ids=tuple(f"holdout-{i}" for i in range(600)),
        shadow_forecast_ids=tuple(f"shadow-{i}" for i in range(400)),
        shadow_settled_ids=tuple(f"shadow-{i}" for i in range(350)),
    )


def test_fixture_partitions_are_disjoint_and_deterministic():
    first = partitions()
    second = FixturePartitionManifest(
        research_training_ids=tuple(reversed(first.research_training_ids)),
        protected_holdout_ids=tuple(reversed(first.protected_holdout_ids)),
        shadow_forecast_ids=tuple(reversed(first.shadow_forecast_ids)),
        shadow_settled_ids=tuple(reversed(first.shadow_settled_ids)),
    )
    assert first.fingerprint() == second.fingerprint()


def test_fixture_overlap_is_rejected_even_when_dataset_fingerprints_differ():
    with pytest.raises(ValueError, match="fixture leakage"):
        FixturePartitionManifest(
            research_training_ids=("match-1", "match-2"),
            protected_holdout_ids=("match-2", "match-3"),
            shadow_forecast_ids=("match-4",),
            shadow_settled_ids=("match-4",),
        )


def test_settled_shadow_ids_must_be_in_forecast_set():
    with pytest.raises(ValueError, match="subset"):
        FixturePartitionManifest(
            research_training_ids=("r1",),
            protected_holdout_ids=("h1",),
            shadow_forecast_ids=("s1",),
            shadow_settled_ids=("s2",),
        )


def test_partition_sample_counts_must_match_evidence():
    with pytest.raises(ValueError, match="holdout fixture count"):
        partitions().validate_sample_counts(holdout(sample_size=599), shadow())


def test_complete_assessment_requires_and_records_partition_evidence():
    result = assess_promotion_eligibility_with_partitions(
        CANDIDATE, research(), holdout(), shadow(), policy(), partitions(),
    )
    assert result["eligible_for_human_promotion_review"] is True
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["fixture_partition_verified"] is True
    assert result["fixture_partition_fingerprint"].startswith("sha256:")
    assert result["assessment_fingerprint"].startswith("sha256:")


def test_shadow_forecasts_cannot_reuse_holdout_fixture_ids():
    valid = partitions()
    with pytest.raises(ValueError, match="fixture leakage"):
        replace(
            valid,
            shadow_forecast_ids=valid.shadow_forecast_ids[:-1] + ("holdout-0",),
        )

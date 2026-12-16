from dataclasses import replace
import hashlib
import json
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.evidence_partition import (
    FixturePartitionManifest,
    assess_promotion_eligibility_with_partitions,
    assess_registered_promotion_eligibility_with_partitions,
)
from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.shadow import ShadowForecastLedger
from omegaplus_engine.strategy.promotion import (
    IndependentValidationEvidence,
    PromotionPolicy,
    ProspectiveShadowEvidence,
)

UTC = timezone.utc
FROZEN = datetime(2025, 1, 1, tzinfo=UTC)
CANDIDATE = "strategy_candidate_a"
BENCHMARK = "champion_v1"
MARKET = "over_2_5"
ARTIFACT_FP = "sha256:" + "7" * 64
RESEARCH_FP = "sha256:" + "1" * 64
HOLDOUT_FP = "sha256:" + "2" * 64
SHADOW_FP = "sha256:" + "3" * 64


def policy(policy_version="research-policy-v1", minimum_shadow_settled_samples=300):
    return PromotionPolicy(
        minimum_holdout_samples=500,
        minimum_shadow_settled_samples=minimum_shadow_settled_samples,
        minimum_shadow_duration_days=30,
        minimum_competitions=2,
        minimum_samples_per_competition=50,
        maximum_holdout_ece=0.05,
        maximum_holdout_mce=0.12,
        maximum_shadow_ece=0.06,
        maximum_shadow_mce=0.15,
        maximum_competition_brier_degradation=0.02,
        minimum_familywise_confidence_level=0.99,
        policy_version=policy_version,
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



def registered_research(registry):
    candidate = StrategyCandidate(
        market_id=MARKET, strategy_family="poisson_decay",
        parameters={"half_life_days": 90, "prior_strength": 8},
        code_version="test:registered-candidate-v1",
        hypothesis="Test immutable research evidence binding.",
    )
    benchmark = StrategyCandidate(
        market_id=MARKET, strategy_family="poisson_decay",
        parameters={"half_life_days": 180, "prior_strength": 8},
        code_version="test:registered-benchmark-v1",
        hypothesis="Frozen champion benchmark.",
    )
    manifest = ExperimentManifest(
        candidate=candidate, dataset_fingerprint=RESEARCH_FP,
        feature_version="features-v1", fit_cutoff_utc=FROZEN,
        evaluation_windows=((FROZEN + timedelta(days=1), FROZEN + timedelta(days=2)),),
        fold_fit_cutoffs_utc=(FROZEN,),
        benchmark_ids=("league_prevalence", benchmark.candidate_id),
        metric_names=("brier_score", "log_loss"),
        holdout_id="sealed-holdout-v1", policy_version="research-policy-v1",
    )
    registry.register(manifest, created_at_utc=FROZEN)
    evaluated_at = FROZEN + timedelta(days=3)
    for benchmark_id in manifest.benchmark_ids:
        registry.record_fold_comparison(
            manifest.experiment_id,
            FoldComparison(
                fold_index=0, benchmark_id=benchmark_id, sample_size=2,
                candidate_log_loss=0.4, candidate_brier_score=0.2,
                benchmark_log_loss=0.5, benchmark_brier_score=0.25,
                evaluated_at_utc=evaluated_at,
            ),
        )
    evidence = {
        "market_id": candidate.market_id,
        "candidate_id": candidate.candidate_id,
        "champion_candidate_id": benchmark.candidate_id,
        "candidate_ids": [candidate.candidate_id],
        "ranking": [{
            "candidate_id": candidate.candidate_id, "rank": 1,
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": True,
            "familywise_adjusted_confidence_level": 0.995,
        }],
        "training_fixture_ids": ["train-1", "eval-1"],
        "evaluation_fixture_ids": ["eval-1", "eval-2"],
        "forecast_rows": [{"match_id": "eval-1"}, {"match_id": "eval-2"}],
        "cohort_evidence_fingerprint": "sha256:" + "8" * 64,
        "promotion_eligible": False,
    }
    evidence["evidence_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    registry.record_evaluation_artifact(manifest.experiment_id, evidence, recorded_at_utc=evaluated_at)
    registry.record_event(
        manifest.experiment_id, "evaluated", actor="test_runner",
        note="Complete immutable research evidence persisted.",
        occurred_at_utc=FROZEN + timedelta(days=4),
    )
    return candidate, benchmark, manifest, evidence


def registered_shadow_ledger(candidate, benchmark):
    ledger = ShadowForecastLedger()
    for index, probability in enumerate((0.95, 0.05, 0.6)):
        kickoff = FROZEN + timedelta(days=index * 31, hours=2)
        ledger.record_paired_forecast(
            candidate, benchmark, match_id=f"shadow-{index}",
            competition="League A", home_team=f"Home {index}", away_team=f"Away {index}",
            kickoff_utc=kickoff, forecast_at_utc=kickoff - timedelta(hours=1),
            candidate_frozen_at_utc=FROZEN, research_dataset_fingerprint=RESEARCH_FP,
            candidate_probability=probability,
            benchmark_probability=0.9 if index == 0 else 0.1 if index == 1 else 0.5,
        )
    for index, outcome in enumerate((True, False)):
        ledger._settle_fixture_impl(
            MARKET, candidate.candidate_id, f"shadow-{index}",
            outcome=outcome, source_provenance="official-results:test", settled_at_utc=FROZEN + timedelta(days=index * 31, hours=3), retrieved_at_utc=FROZEN + timedelta(days=index * 31, hours=3, minutes=5),
        )
    return ledger


def registered_partitions():
    return FixturePartitionManifest(
        research_training_ids=("train-1", "eval-1"),
        research_evaluation_ids=("eval-1", "eval-2"),
        protected_holdout_ids=tuple(f"holdout-{i}" for i in range(600)),
        shadow_forecast_ids=("shadow-0", "shadow-1", "shadow-2"),
        shadow_settled_ids=("shadow-0", "shadow-1"),
    )



def test_registered_promotion_rejects_ledger_configured_for_unverified_settlement():
    registry = ExperimentRegistry()
    candidate, benchmark, manifest, _ = registered_research(registry)
    ledger = ShadowForecastLedger(allow_unverified_settlement=True)
    try:
        with pytest.raises(PermissionError, match="promotion evidence cannot use a ledger configured for unverified settlement"):
            assess_registered_promotion_eligibility_with_partitions(
                registry, manifest.experiment_id,
                holdout(
                    candidate_id=candidate.candidate_id,
                    candidate_artifact_fingerprint=candidate.artifact_fingerprint,
                    benchmark_id=benchmark.candidate_id,
                ),
                ledger, policy(minimum_shadow_settled_samples=2), registered_partitions(),
            )
    finally:
        ledger.close()
        registry.close()


def test_registered_promotion_assessment_binds_artifact_candidate_and_exact_fixture_sets():
    registry = ExperimentRegistry()
    candidate, benchmark, manifest, evidence = registered_research(registry)
    result = assess_registered_promotion_eligibility_with_partitions(
        registry,
        manifest.experiment_id,
        holdout(
            candidate_id=candidate.candidate_id,
            candidate_artifact_fingerprint=candidate.artifact_fingerprint,
            benchmark_id=benchmark.candidate_id,
        ),
        registered_shadow_ledger(candidate, benchmark),
        policy(minimum_shadow_settled_samples=2),
        registered_partitions(),
    )
    assert result["eligible_for_human_promotion_review"] is True
    assert result["fixture_partition_verified"] is True
    assert result["experiment_id"] == manifest.experiment_id
    assert result["research_artifact_id"].startswith("evaluation_")
    assert result["candidate_artifact_fingerprint"] == candidate.artifact_fingerprint
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    registry.close()


def test_registered_promotion_assessment_rejects_research_fixture_set_mismatch():
    registry = ExperimentRegistry()
    candidate, benchmark, manifest, _ = registered_research(registry)
    invalid_partitions = replace(
        registered_partitions(),
        research_evaluation_ids=("eval-1", "different-eval"),
    )
    with pytest.raises(ValueError, match="research evaluation fixture IDs do not match"):
        assess_registered_promotion_eligibility_with_partitions(
            registry,
            manifest.experiment_id,
            holdout(
                candidate_id=candidate.candidate_id,
                candidate_artifact_fingerprint=candidate.artifact_fingerprint,
                benchmark_id=benchmark.candidate_id,
            ),
            registered_shadow_ledger(candidate, benchmark),
            policy(minimum_shadow_settled_samples=2),
            invalid_partitions,
        )
    registry.close()


def test_registered_promotion_assessment_rejects_unfinished_experiment():
    registry = ExperimentRegistry()
    candidate = StrategyCandidate(
        market_id=MARKET, strategy_family="poisson_decay",
        parameters={"half_life_days": 90, "prior_strength": 8},
        code_version="test:unfinished-candidate",
        hypothesis="Must not be reviewable before evaluation.",
    )
    manifest = ExperimentManifest(
        candidate=candidate, dataset_fingerprint=RESEARCH_FP,
        feature_version="features-v1", fit_cutoff_utc=FROZEN,
        evaluation_windows=((FROZEN + timedelta(days=1), FROZEN + timedelta(days=2)),),
        fold_fit_cutoffs_utc=(FROZEN,), benchmark_ids=("league_prevalence",),
        metric_names=("brier_score", "log_loss"), holdout_id="sealed",
        policy_version="research-policy-v1",
    )
    registry.register(manifest, created_at_utc=FROZEN)
    with pytest.raises(ValueError, match="fully evaluated registered experiment"):
        assess_registered_promotion_eligibility_with_partitions(
            registry, manifest.experiment_id, holdout(), ShadowForecastLedger(allow_unverified_settlement=True), policy(),
            registered_partitions(),
        )
    registry.close()


def test_research_training_and_evaluation_sets_may_overlap_across_rolling_folds():
    item = registered_partitions()
    assert set(item.research_training_ids) & set(item.research_evaluation_ids) == {"eval-1"}
    assert item.fingerprint().startswith("sha256:")



def test_registered_promotion_assessment_rejects_policy_version_mismatch():
    registry = ExperimentRegistry()
    candidate, benchmark, manifest, _ = registered_research(registry)
    with pytest.raises(ValueError, match="policy version does not match"):
        assess_registered_promotion_eligibility_with_partitions(
            registry,
            manifest.experiment_id,
            holdout(
                candidate_id=candidate.candidate_id,
                candidate_artifact_fingerprint=candidate.artifact_fingerprint,
                benchmark_id=benchmark.candidate_id,
            ),
            registered_shadow_ledger(candidate, benchmark),
            policy(policy_version="unapproved-policy-v2", minimum_shadow_settled_samples=2),
            registered_partitions(),
        )
    registry.close()



def test_registered_promotion_assessment_requires_freeze_time_to_match_registry():
    registry = ExperimentRegistry()
    candidate, benchmark, manifest, _ = registered_research(registry)
    with pytest.raises(ValueError, match="holdout candidate freeze timestamp must match"):
        assess_registered_promotion_eligibility_with_partitions(
            registry,
            manifest.experiment_id,
            holdout(
                candidate_id=candidate.candidate_id,
                candidate_artifact_fingerprint=candidate.artifact_fingerprint,
                candidate_frozen_at_utc=FROZEN + timedelta(hours=1),
            ),
            registered_shadow_ledger(candidate, benchmark),
            policy(minimum_shadow_settled_samples=2),
            registered_partitions(),
        )
    registry.close()

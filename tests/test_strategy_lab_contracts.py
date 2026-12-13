from datetime import datetime, timezone

import pytest

from omegaplus_engine.strategy_lab.contracts import (
    ExperimentManifest,
    ExperimentState,
    FoldResult,
    PromotionDecision,
    StrategyCandidate,
)

NOW = datetime(2026, 12, 14, 0, 0, tzinfo=timezone.utc)


def candidate():
    return StrategyCandidate.create(
        market_id="match_goals_over_2_5",
        grammar_version="v1",
        code_version="abc123",
        hypothesis="Compare two approved decay windows",
        parameters={"decay_days": 90, "use_home_away_split": True},
    )


def manifest(**overrides):
    values = dict(
        candidate=candidate(),
        created_at=NOW,
        data_fingerprint="sha256:dataset",
        source_provenance="release-2026-12",
        feature_version="features-v2",
        information_cutoff=datetime(2026, 12, 13, 23, 0, tzinfo=timezone.utc),
        fold_plan=[{"train_end": "2026-09-01", "test_start": "2026-09-02"}],
        holdout_id="sealed-2026-q4",
        baseline_ids=("league_prevalence_v1",),
        champion_id=None,
        policy_version="promotion-v1",
    )
    values.update(overrides)
    return ExperimentManifest.create(**values)


def test_candidate_identity_is_deterministic_and_parameter_order_independent():
    first = candidate()
    second = StrategyCandidate.create(
        market_id="match_goals_over_2_5",
        grammar_version="v1",
        code_version="abc123",
        hypothesis="Compare two approved decay windows",
        parameters={"use_home_away_split": True, "decay_days": 90},
    )
    assert first.strategy_id == second.strategy_id
    assert first.parameters_json == second.parameters_json


def test_candidate_rejects_non_object_and_non_finite_parameters():
    with pytest.raises(ValueError):
        StrategyCandidate("id", "market", "v1", "code", "hypothesis", "[]")
    with pytest.raises(ValueError):
        StrategyCandidate.create(
            market_id="m", grammar_version="v1", code_version="c",
            hypothesis="h", parameters={"weight": float("nan")}
        )


def test_manifest_identity_is_deterministic():
    assert manifest().experiment_id == manifest().experiment_id


def test_manifest_rejects_future_information_cutoff():
    with pytest.raises(ValueError, match="after experiment creation"):
        manifest(information_cutoff=datetime(2026, 12, 14, 0, 1, tzinfo=timezone.utc))


def test_manifest_requires_unique_baselines_and_nonempty_fold_plan():
    with pytest.raises(ValueError, match="unique"):
        manifest(baseline_ids=("baseline", "baseline"))
    with pytest.raises(ValueError, match="non-empty fold"):
        manifest(fold_plan=[])


def test_fold_result_rejects_invalid_metrics_and_sample_size():
    with pytest.raises(ValueError, match="sample_size"):
        FoldResult("e", "f", "m", 0, 0.4, 0.2, 0.5, 0.3, NOW)
    with pytest.raises(ValueError, match="log_loss"):
        FoldResult("e", "f", "m", 10, float("nan"), 0.2, 0.5, 0.3, NOW)


def test_approved_decision_requires_explicit_approver():
    with pytest.raises(ValueError, match="approver"):
        PromotionDecision("e", ExperimentState.APPROVED, "policy-v1", NOW, "passed")
    decision = PromotionDecision("e", ExperimentState.APPROVED, "policy-v1", NOW, "passed", "reviewer")
    assert decision.state is ExperimentState.APPROVED


def test_decision_reason_is_mandatory():
    with pytest.raises(ValueError, match="reason"):
        PromotionDecision("e", ExperimentState.REJECTED, "policy-v1", NOW, "")

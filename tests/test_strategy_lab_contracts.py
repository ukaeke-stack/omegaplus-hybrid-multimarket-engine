from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy_lab.contracts import (
    ExperimentManifest,
    ExperimentState,
    FoldResult,
    PromotionDecision,
    StrategyCandidate,
    TemporalFold,
)

UTC = timezone.utc
START = datetime(2026, 1, 1, tzinfo=UTC)


def candidate():
    return StrategyCandidate(
        strategy_id="dc-v2-over25",
        market_id="over_2_5",
        hypothesis="Decay recent matches more strongly",
        code_version="git:abc123",
        grammar_version="grammar-v1",
        parameters={"decay_days": 180, "blend": [0.6, 0.4]},
        parent_strategy_id="champion-v1",
    )


def fold():
    return TemporalFold(
        fold_id="fold-1",
        train_cutoff_utc=START,
        evaluation_start_utc=START + timedelta(days=1),
        evaluation_end_utc=START + timedelta(days=31),
    )


def manifest():
    return ExperimentManifest(
        experiment_id="exp-test-001",
        created_at_utc=START,
        candidate=candidate(),
        data_fingerprint="sha256:dataset",
        feature_version="features-v3",
        max_information_cutoff_utc=START,
        folds=(fold(),),
        holdout_id="sealed-2026",
        baseline_ids=("league-prevalence-v1", "champion-v1"),
        champion_strategy_id="champion-v1",
        metric_names=("log_loss", "brier_score"),
        promotion_policy_version="policy-v1",
    )


def test_candidate_parameters_are_copied_as_json_values():
    params = {"decay": 30}
    item = StrategyCandidate("s1", "over_2_5", "hypothesis", "v1", "g1", params)
    params["decay"] = 999
    assert item.parameters == {"decay": 30}


def test_candidate_rejects_non_json_and_non_finite_parameters():
    with pytest.raises(ValueError):
        StrategyCandidate("s1", "over_2_5", "hypothesis", "v1", "g1", {"x": float("nan")})


def test_temporal_fold_requires_strict_chronology():
    with pytest.raises(ValueError):
        TemporalFold("bad", START, START, START + timedelta(days=2))


def test_manifest_requires_unique_folds_and_baselines():
    with pytest.raises(ValueError):
        ExperimentManifest(
            "e", START, candidate(), "data", "f3", START,
            (fold(), fold()), "holdout", ("baseline",), "champion",
            ("brier",), "policy",
        )


def test_manifest_fingerprint_is_deterministic():
    assert manifest().fingerprint() == manifest().fingerprint()
    assert len(manifest().fingerprint()) == 64


def test_deterministic_experiment_id_is_order_independent():
    left = ExperimentManifest.deterministic_id({"b": 2, "a": 1})
    right = ExperimentManifest.deterministic_id({"a": 1, "b": 2})
    assert left == right
    assert left.startswith("exp_")


def test_fold_result_rejects_non_finite_metrics():
    with pytest.raises(ValueError):
        FoldResult("e", "f", 10, {"brier": float("inf")}, {})


def test_approval_requires_every_gate_to_pass():
    with pytest.raises(ValueError):
        PromotionDecision("e", ExperimentState.APPROVED, "p1",
                          {"leakage": True, "sample_size": False}, "sample too small")


def test_shadow_requires_integrity_gates():
    with pytest.raises(ValueError):
        PromotionDecision("e", ExperimentState.SHADOW, "p1",
                          {"provenance": False}, "missing provenance")


def test_rejection_can_preserve_failed_gate_evidence():
    decision = PromotionDecision("e", ExperimentState.REJECTED, "p1",
                                 {"leakage": True, "minimum_effect": False},
                                 "pre-registered effect threshold not met")
    assert decision.state == ExperimentState.REJECTED
    assert decision.gates["minimum_effect"] is False

from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.workflow import (
    generate_and_evaluate_registered_cohort,
    run_registered_candidate_cohort,
)

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)


def candidate(family="poisson_decay"):
    params = {"half_life_days": 90, "prior_strength": 8}
    if family == "dixon_coles_decay":
        params["rho"] = -0.05
    return StrategyCandidate(
        "over_2_5", family, params, "test:workflow",
        "Verify registration precedes complete evidence persistence.",
    )


def records():
    scores = [(2, 1), (0, 0), (1, 2), (3, 1), (1, 1), (2, 2),
              (0, 1), (4, 0), (2, 0), (1, 2), (0, 0), (3, 2)]
    teams = [("A", "B"), ("B", "C"), ("C", "A")]
    return [
        MatchRecord(str(day), BASE + timedelta(days=day), "League",
                    *teams[(day - 1) % 3], *scores[(day - 1) % len(scores)],
                    "test-source", BASE + timedelta(days=day, hours=2))
        for day in range(1, 13)
    ]


def folds():
    return (
        EvaluationFold("fold-1", BASE + timedelta(days=4), BASE + timedelta(days=5),
                       BASE + timedelta(days=8)),
        EvaluationFold("fold-2", BASE + timedelta(days=8), BASE + timedelta(days=9),
                       BASE + timedelta(days=12)),
    )


def run(registry, *, models=None, minimum_total_samples=1):
    return run_registered_candidate_cohort(
        models or (candidate(), candidate("dixon_coles_decay")),
        records(), folds(), registry,
        dataset_fingerprint="sha256:" + "a" * 64,
        feature_version="features:v1",
        fit_cutoff_utc=BASE + timedelta(days=4),
        holdout_id="sealed-holdout-v1",
        policy_version="research-policy-v1",
        evaluated_at_utc=datetime(2027, 1, 1, tzinfo=UTC),
        champion=candidate("poisson_decay") if models else StrategyCandidate(
            "over_2_5", "dixon_coles_decay",
            {"half_life_days": 90, "prior_strength": 8, "rho": -0.05},
            "test:champion", "Independent frozen benchmark.",
        ),
        minimum_total_samples=minimum_total_samples,
        bootstrap_iterations=200,
        confidence_level=0.95,
    )


def test_cohort_pre_registers_and_persists_complete_evidence_for_every_candidate():
    registry = ExperimentRegistry()
    result = run(registry)
    assert len(result["experiment_ids"]) == 2
    assert result["registry_status"] == "evaluated"
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert [row["rank"] for row in result["ranking"]] == [1, 2]
    for experiment_id in result["experiment_ids"]:
        stored = registry.get(experiment_id)
        assert stored["status"] == "evaluated"
        assert len(stored["fold_comparisons"]) == 4
        assert stored["evaluation_artifact"] is not None
        assert stored["evaluation_artifact"]["evidence"]["promotion_eligible"] is False
    registry.close()


def test_failed_evaluation_leaves_all_candidates_pre_registered_and_proposed():
    registry = ExperimentRegistry()
    with pytest.raises(ValueError, match="minimum_total_samples"):
        run(registry, minimum_total_samples=100)
    stored = registry.list_experiments()
    assert len(stored) == 2
    assert all(item["status"] == "proposed" for item in stored)
    assert all(item["evaluation_artifact"] is None for item in stored)
    registry.close()


def test_workflow_rejects_mixed_market_or_duplicate_candidates_before_registration():
    registry = ExperimentRegistry()
    invalid = StrategyCandidate(
        "btts", "poisson_decay",
        {"half_life_days": 90, "prior_strength": 8},
        "test:workflow", "Different market.",
    )
    with pytest.raises(ValueError, match="same market"):
        run(registry, models=(candidate(), invalid))
    assert registry.list_experiments() == []
    registry.close()


def test_generated_workflow_is_deterministic_bounded_and_research_only():
    kwargs = dict(
        market_id="over_2_5", code_version="test:generated-cycle",
        matches=records(), folds=folds(),
        dataset_fingerprint="sha256:" + "b" * 64,
        feature_version="features:v1",
        fit_cutoff_utc=BASE + timedelta(days=4),
        holdout_id="generated-holdout-v1",
        policy_version="research-policy-v1",
        evaluated_at_utc=datetime(2027, 1, 1, tzinfo=UTC),
        strategy_families=("poisson_decay",),
        max_candidates=20, bootstrap_iterations=100,
    )
    first_registry = ExperimentRegistry()
    first = generate_and_evaluate_registered_cohort(
        **kwargs, registry=first_registry,
    )
    second_registry = ExperimentRegistry()
    second = generate_and_evaluate_registered_cohort(
        **kwargs, registry=second_registry,
    )
    assert first["generated_candidate_count"] == 15
    assert first["search_space_fingerprint"] == second["search_space_fingerprint"]
    assert first["search_space"]["candidate_ids"] == second["search_space"]["candidate_ids"]
    assert first["experiment_ids"] == second["experiment_ids"]
    assert first["promotion_eligible"] is False
    assert first["deployment_authorized"] is False
    assert len(first_registry.list_experiments()) == 15
    for experiment_id in first["experiment_ids"]:
        stored = first_registry.get(experiment_id)
        artifact_evidence = stored["evaluation_artifact"]["evidence"]
        assert stored["status"] == "evaluated"
        assert artifact_evidence["cohort_evidence_fingerprint"] == first["evidence_fingerprint"]
        assert len(artifact_evidence["ranking"]) == 15
        assert artifact_evidence["training_fixture_ids"]
        assert artifact_evidence["evaluation_fixture_ids"]
    first_registry.close()
    second_registry.close()


def test_generated_workflow_rejects_candidate_budget_before_registry_writes():
    registry = ExperimentRegistry()
    with pytest.raises(ValueError, match="exceeds max_candidates"):
        generate_and_evaluate_registered_cohort(
            "over_2_5", "test:budget", records(), folds(), registry,
            dataset_fingerprint="sha256:" + "c" * 64,
            feature_version="features:v1",
            fit_cutoff_utc=BASE + timedelta(days=4),
            holdout_id="budget-holdout-v1",
            policy_version="research-policy-v1",
            evaluated_at_utc=datetime(2027, 1, 1, tzinfo=UTC),
            strategy_families=("poisson_decay",),
            max_candidates=14,
        )
    assert registry.list_experiments() == []
    registry.close()



def test_generated_workflow_requires_first_fold_cutoff_to_match_manifest_input():
    registry = ExperimentRegistry()
    with pytest.raises(ValueError, match="match the first registered fold cutoff"):
        generate_and_evaluate_registered_cohort(
            "over_2_5", "test:cutoff-mismatch", records(), folds(), registry,
            dataset_fingerprint="sha256:" + "e" * 64,
            feature_version="features:v1",
            fit_cutoff_utc=BASE + timedelta(days=3),
            holdout_id="cutoff-holdout-v1",
            policy_version="research-policy-v1",
            evaluated_at_utc=datetime(2027, 1, 1, tzinfo=UTC),
            strategy_families=("poisson_decay",),
            max_candidates=20,
        )
    assert registry.list_experiments() == []
    registry.close()



def test_refinement_rechecks_ranking_claims_against_immutable_registry_artifacts():
    from copy import deepcopy
    from omegaplus_engine.strategy.workflow import generate_refined_candidates_from_registered_cohort

    registry = ExperimentRegistry()
    parents = (candidate(), candidate("dixon_coles_decay"))
    result = run(registry)
    refined = generate_refined_candidates_from_registered_cohort(
        registry, parents, result, "test:refined",
    )
    assert isinstance(refined, tuple)
    assert all(item.parent_strategy_id in {parent.candidate_id for parent in parents} for item in refined)

    forged = deepcopy(result)
    forged["ranking"][0]["evidence_fingerprint"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="fingerprint does not match registry"):
        generate_refined_candidates_from_registered_cohort(
            registry, parents, forged, "test:forged",
        )

    forged_decision = deepcopy(result)
    forged_decision["ranking"][0]["beats_benchmark_on_both_metrics_with_adjusted_intervals"] = not (
        forged_decision["ranking"][0]["beats_benchmark_on_both_metrics_with_adjusted_intervals"]
    )
    with pytest.raises(ValueError, match="differs from immutable paired evidence"):
        generate_refined_candidates_from_registered_cohort(
            registry, parents, forged_decision, "test:forged-decision",
        )
    registry.close()



def test_refinement_rejects_registry_artifact_content_that_fails_fingerprint(monkeypatch):
    from copy import deepcopy
    from omegaplus_engine.strategy.workflow import generate_refined_candidates_from_registered_cohort

    registry = ExperimentRegistry()
    parents = (candidate(), candidate("dixon_coles_decay"))
    result = run(registry)
    original_get = registry.get

    def tampered_get(experiment_id):
        stored = deepcopy(original_get(experiment_id))
        stored["evaluation_artifact"]["evidence"]["sample_size"] += 1
        return stored

    monkeypatch.setattr(registry, "get", tampered_get)
    with pytest.raises(ValueError, match="content does not match its SHA-256 fingerprint"):
        generate_refined_candidates_from_registered_cohort(
            registry, parents, result, "test:tampered-artifact",
        )
    registry.close()


def prospective_records():
    return [
        MatchRecord(
            f"future-{item.match_id}",
            item.kickoff_utc + timedelta(days=14),
            item.competition, item.home_team, item.away_team,
            item.home_goals, item.away_goals, item.source,
            item.retrieved_at_utc + timedelta(days=14),
        )
        for item in records()
    ]


def prospective_folds():
    return (
        EvaluationFold(
            "future-fold-1", BASE + timedelta(days=19), BASE + timedelta(days=20),
            BASE + timedelta(days=22),
        ),
        EvaluationFold(
            "future-fold-2", BASE + timedelta(days=23), BASE + timedelta(days=24),
            BASE + timedelta(days=26),
        ),
    )


def test_refined_candidate_is_compared_with_parent_only_on_later_fixtures():
    from omegaplus_engine.strategy.workflow import run_prospective_refinement_validation

    registry = ExperimentRegistry()
    parent = candidate()
    parent_result = run(registry)
    child = StrategyCandidate(
        "over_2_5", "poisson_decay",
        {"half_life_days": 120, "prior_strength": 8},
        "test:prospective-child", "Test a refined decay parameter prospectively.",
        parent_strategy_id=parent.candidate_id,
    )
    result = run_prospective_refinement_validation(
        (child,), parent, parent_result, registry,
        prospective_records(), prospective_folds(), registry,
        dataset_fingerprint=__import__("omegaplus_engine.strategy.workflow", fromlist=["compute_match_dataset_fingerprint"]).compute_match_dataset_fingerprint(prospective_records()),
        feature_version="features:v2", holdout_id="future-holdout-v2",
        policy_version="research-policy-v2",
        evaluated_at_utc=datetime(2027, 1, 2, tzinfo=UTC),
        bootstrap_iterations=100,
    )
    assert result["validation_mode"] == "prospective_parent_comparison"
    assert result["parent_candidate_id"] == parent.candidate_id
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["ranking"][0]["comparison_benchmark"] == "champion"
    stored = registry.get(result["experiment_ids"][0])
    assert stored["manifest"]["holdout_id"] == "future-holdout-v2"
    parent_stored = registry.get(parent_result["experiment_ids"][0])
    assert stored["manifest"]["dataset_fingerprint"] != parent_stored["manifest"]["dataset_fingerprint"]
    registry.close()


def test_prospective_validation_rejects_reused_dataset_fingerprint():
    from omegaplus_engine.strategy.workflow import run_prospective_refinement_validation

    registry = ExperimentRegistry()
    parent = candidate()
    parent_result = run(registry)
    child = StrategyCandidate(
        "over_2_5", "poisson_decay",
        {"half_life_days": 120, "prior_strength": 8},
        "test:prospective-child", "Test a refined decay parameter prospectively.",
        parent_strategy_id=parent.candidate_id,
    )
    with pytest.raises(ValueError, match="new dataset fingerprint"):
        run_prospective_refinement_validation(
            (child,), parent, parent_result, registry,
            prospective_records(), prospective_folds(), registry,
            dataset_fingerprint="sha256:" + "a" * 64,
            feature_version="features:v2", holdout_id="future-holdout-v2",
            policy_version="research-policy-v2",
            evaluated_at_utc=datetime(2027, 1, 2, tzinfo=UTC),
        )
    registry.close()


def test_prospective_validation_rejects_parent_evaluation_fixture_reuse():
    from omegaplus_engine.strategy.workflow import run_prospective_refinement_validation

    registry = ExperimentRegistry()
    parent = candidate()
    parent_result = run(registry)
    child = StrategyCandidate(
        "over_2_5", "poisson_decay",
        {"half_life_days": 120, "prior_strength": 8},
        "test:prospective-child", "Test a refined decay parameter prospectively.",
        parent_strategy_id=parent.candidate_id,
    )
    future = prospective_records()
    future[0] = records()[4]
    with pytest.raises(ValueError, match="cannot reuse parent evaluation fixtures"):
        run_prospective_refinement_validation(
            (child,), parent, parent_result, registry,
            future, prospective_folds(), registry,
            dataset_fingerprint="sha256:" + "f" * 64,
            feature_version="features:v2", holdout_id="future-holdout-v2",
            policy_version="research-policy-v2",
            evaluated_at_utc=datetime(2027, 1, 2, tzinfo=UTC),
        )
    registry.close()


def test_prospective_validation_rejects_caller_supplied_unverified_dataset_fingerprint():
    from omegaplus_engine.strategy.workflow import run_prospective_refinement_validation

    registry = ExperimentRegistry()
    parent = candidate()
    parent_result = run(registry)
    child = StrategyCandidate(
        "over_2_5", "poisson_decay",
        {"half_life_days": 120, "prior_strength": 8},
        "test:prospective-child", "Test a refined decay parameter prospectively.",
        parent_strategy_id=parent.candidate_id,
    )
    with pytest.raises(ValueError, match="does not match canonical prospective match records"):
        run_prospective_refinement_validation(
            (child,), parent, parent_result, registry,
            prospective_records(), prospective_folds(), registry,
            dataset_fingerprint="sha256:" + "d" * 64,
            feature_version="features:v2", holdout_id="future-holdout-v2",
            policy_version="research-policy-v2",
            evaluated_at_utc=datetime(2027, 1, 2, tzinfo=UTC),
        )
    registry.close()

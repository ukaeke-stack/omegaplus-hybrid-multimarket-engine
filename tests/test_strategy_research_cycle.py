from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy import research_cycle as cycle
from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.registry import ExperimentRegistry

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)


def candidate(half_life: int, parent: str | None = None) -> StrategyCandidate:
    return StrategyCandidate(
        "over_2_5",
        "poisson_decay",
        {"half_life_days": half_life, "prior_strength": 8},
        "test:cycle",
        f"Cycle candidate {half_life}",
        parent_strategy_id=parent,
    )


def fold() -> EvaluationFold:
    return EvaluationFold(
        "fold-1",
        BASE + timedelta(days=2),
        BASE + timedelta(days=3),
        BASE + timedelta(days=4),
    )


def kwargs(registry, *, max_rounds=2):
    return {
        "registry": registry,
        "seed_candidates": (candidate(90),),
        "matches": (),
        "folds": (fold(),),
        "dataset_fingerprint": "sha256:" + "a" * 64,
        "feature_version": "features:v1",
        "fit_cutoff_utc": BASE + timedelta(days=2),
        "holdout_id": "sealed-v1",
        "policy_version": "research-v1",
        "evaluated_at_utc": BASE + timedelta(days=5),
        "max_rounds": max_rounds,
    }


def test_bounded_cycle_evaluates_then_refines_only_from_registry_verified_evidence(monkeypatch):
    registry = ExperimentRegistry()
    seed = candidate(90)
    child = candidate(120, seed.candidate_id)
    calls = []

    def evaluate(current, matches, folds, active_registry, **options):
        calls.append(tuple(item.candidate_id for item in current))
        return {
            "status": "research_cohort_only",
            "experiment_ids": [f"experiment-{len(calls)}"],
            "evidence_fingerprint": f"sha256:{len(calls):064d}",
            "ranking": [],
            "promotion_eligible": False,
            "deployment_authorized": False,
        }

    def refine(active_registry, parents, result, code_version, *, max_candidates):
        assert parents == (seed,)
        assert result["promotion_eligible"] is False
        assert code_version.startswith("research-cycle:sha256:")
        return (child,)

    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", evaluate)
    monkeypatch.setattr(cycle, "generate_refined_candidates_from_registered_cohort", refine)
    result = cycle.run_bounded_research_cycle(**kwargs(registry))

    assert calls == [(seed.candidate_id,), (child.candidate_id,)]
    assert result["rounds_completed"] == 2
    assert result["stop_reason"] == "maximum_rounds_reached"
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["production_model_changed"] is False
    registry.close()


def test_cycle_stops_when_no_refinement_is_supported_by_evidence(monkeypatch):
    registry = ExperimentRegistry()
    monkeypatch.setattr(
        cycle,
        "run_registered_candidate_cohort",
        lambda *args, **kwargs: {
            "experiment_ids": ["experiment-1"],
            "evidence_fingerprint": "sha256:" + "b" * 64,
            "ranking": [],
            "promotion_eligible": False,
            "deployment_authorized": False,
        },
    )
    monkeypatch.setattr(
        cycle, "generate_refined_candidates_from_registered_cohort",
        lambda *args, **kwargs: (),
    )
    result = cycle.run_bounded_research_cycle(**kwargs(registry))
    assert result["rounds_completed"] == 1
    assert result["stop_reason"] == "no_evidence_qualified_refinements"
    registry.close()


def test_cycle_rejects_any_cohort_that_claims_promotion_or_deployment(monkeypatch):
    registry = ExperimentRegistry()
    monkeypatch.setattr(
        cycle,
        "run_registered_candidate_cohort",
        lambda *args, **kwargs: {
            "promotion_eligible": True,
            "deployment_authorized": False,
        },
    )
    with pytest.raises(ValueError, match="research-only authorization boundary"):
        cycle.run_bounded_research_cycle(**kwargs(registry, max_rounds=1))
    registry.close()


def test_cycle_fingerprint_is_stable_for_identical_frozen_inputs(monkeypatch):
    registry = ExperimentRegistry()
    monkeypatch.setattr(
        cycle,
        "run_registered_candidate_cohort",
        lambda *args, **kwargs: {
            "experiment_ids": ["experiment-1"],
            "evidence_fingerprint": "sha256:" + "c" * 64,
            "ranking": [],
            "promotion_eligible": False,
            "deployment_authorized": False,
        },
    )
    first = cycle.run_bounded_research_cycle(**kwargs(registry, max_rounds=1))
    second = cycle.run_bounded_research_cycle(**kwargs(registry, max_rounds=1))
    assert first["research_cycle_fingerprint"] == second["research_cycle_fingerprint"]
    registry.close()


def test_durable_cycle_resumes_after_interruption_without_repeating_completed_round(monkeypatch, tmp_path):
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal
    # This test isolates journal resume semantics; registry-evidence validation
    # has dedicated tests and is intentionally stubbed here.
    monkeypatch.setattr(cycle, "_verify_checkpoint_registry_evidence", lambda *args, **kwargs: None)

    registry = ExperimentRegistry()
    journal = ResearchCycleJournal(tmp_path / "durable-cycle.sqlite3")
    seed = candidate(90)
    child = candidate(120, seed.candidate_id)
    evaluated = []

    def evaluate(current, matches, folds, active_registry, **options):
        evaluated.append(tuple(item.candidate_id for item in current))
        if len(evaluated) == 2:
            raise RuntimeError("simulated worker interruption")
        return {
            "experiment_ids": ["experiment-round-1"],
            "evidence_fingerprint": "sha256:" + "d" * 64,
            "ranking": [{
                "rank": 1,
                "candidate_id": current[0].candidate_id,
                "market_id": "over_2_5",
                "brier_score": 0.2,
                "log_loss": 0.5,
                "comparison_benchmark": "league_prevalence",
                "familywise_adjusted_confidence_level": 0.95,
                "comparison_count": 2,
                "beats_benchmark_on_both_metrics_with_adjusted_intervals": False,
                "research_status": "candidate_research_rank_only",
                "experiment_id": "experiment-round-1",
                "evaluation_artifact_id": "evaluation_round_1",
                "evidence_fingerprint": "sha256:" + "e" * 64,
            }],
            "promotion_eligible": False,
            "deployment_authorized": False,
        }

    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", evaluate)
    monkeypatch.setattr(
        cycle, "generate_refined_candidates_from_registered_cohort",
        lambda *args, **kwargs: (child,),
    )
    options = kwargs(registry, max_rounds=2)
    options.update(journal=journal, worker_id="worker-a")
    with pytest.raises(RuntimeError, match="simulated worker interruption"):
        cycle.run_bounded_research_cycle(**options)

    resumed = cycle.run_bounded_research_cycle(**options)
    # Round one is not repeated; the interrupted, uncheckpointed round two is retried.
    assert evaluated == [(seed.candidate_id,), (child.candidate_id,), (child.candidate_id,)]
    assert resumed["rounds_completed"] == 2
    assert resumed["resumed_from_round"] == 1
    assert resumed["production_model_changed"] is False

    # A completed cycle is read idempotently and does not evaluate again.
    repeated = cycle.run_bounded_research_cycle(**options)
    assert len(evaluated) == 3
    assert repeated["rounds_completed"] == 2
    registry.close()


def test_durable_cycle_heartbeat_keeps_lease_alive_during_long_evaluation(monkeypatch, tmp_path):
    import time
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    registry = ExperimentRegistry()
    journal = ResearchCycleJournal(tmp_path / "heartbeat-cycle.sqlite3")

    def slow_evaluate(*args, **kwargs):
        time.sleep(1.3)
        return {
            "experiment_ids": ["slow-experiment"],
            "evidence_fingerprint": "sha256:" + "e" * 64,
            "ranking": [],
            "promotion_eligible": False,
            "deployment_authorized": False,
        }

    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", slow_evaluate)
    options = kwargs(registry, max_rounds=1)
    options.update(journal=journal, worker_id="worker-a", lease_seconds=1)
    result = cycle.run_bounded_research_cycle(**options)

    assert result["rounds_completed"] == 1
    assert journal.get_cycle(result["research_cycle_fingerprint"])["status"] == "completed"
    registry.close()


def test_checkpoint_restore_validates_candidate_lineage_and_evidence_identity():
    seed = candidate(90)
    child = candidate(120, seed.candidate_id)
    checkpoint = {
        "round_result": {
            "round": 1,
            "candidate_ids": [seed.candidate_id],
            "experiment_ids": ["experiment-1"],
            "evidence_fingerprint": "sha256:" + "a" * 64,
            "ranking": [{
                "rank": 1,
                "candidate_id": seed.candidate_id,
                "market_id": "over_2_5",
                "brier_score": 0.2,
                "log_loss": 0.5,
                "comparison_benchmark": "league_prevalence",
                "familywise_adjusted_confidence_level": 0.95,
                "comparison_count": 2,
                "beats_benchmark_on_both_metrics_with_adjusted_intervals": False,
                "research_status": "candidate_research_rank_only",
                "experiment_id": "experiment-1",
                "evaluation_artifact_id": "evaluation_test",
                "evidence_fingerprint": "sha256:" + "c" * 64,
            }],
        },
        "next_candidates": [child.to_dict()],
        "stop_reason": None,
    }

    restored, stop_reason = cycle._restore_checkpoint_candidates(
        checkpoint,
        expected_round=1,
        expected_candidate_ids=[seed.candidate_id],
        max_rounds=2,
    )
    assert tuple(item.candidate_id for item in restored) == (child.candidate_id,)
    assert stop_reason is None

    checkpoint["round_result"]["candidate_ids"] = ["strategy_wrong"]
    with pytest.raises(ValueError, match="candidate lineage"):
        cycle._restore_checkpoint_candidates(
            checkpoint,
            expected_round=1,
            expected_candidate_ids=[seed.candidate_id],
            max_rounds=2,
        )


def test_checkpoint_restore_rejects_candidate_manifest_identity_and_unknown_parent():
    seed = candidate(90)
    child = candidate(120, "strategy_unknown")
    checkpoint = {
        "round_result": {
            "round": 1,
            "candidate_ids": [seed.candidate_id],
            "experiment_ids": ["experiment-1"],
            "evidence_fingerprint": "sha256:" + "b" * 64,
            "ranking": [{
                "rank": 1,
                "candidate_id": seed.candidate_id,
                "market_id": "over_2_5",
                "brier_score": 0.2,
                "log_loss": 0.5,
                "comparison_benchmark": "league_prevalence",
                "familywise_adjusted_confidence_level": 0.95,
                "comparison_count": 2,
                "beats_benchmark_on_both_metrics_with_adjusted_intervals": False,
                "research_status": "candidate_research_rank_only",
                "experiment_id": "experiment-1",
                "evaluation_artifact_id": "evaluation_test",
                "evidence_fingerprint": "sha256:" + "c" * 64,
            }],
        },
        "next_candidates": [child.to_dict()],
        "stop_reason": None,
    }
    with pytest.raises(ValueError, match="unknown parent"):
        cycle._restore_checkpoint_candidates(
            checkpoint,
            expected_round=1,
            expected_candidate_ids=[seed.candidate_id],
            max_rounds=2,
        )

    checkpoint["next_candidates"][0]["candidate_id"] = "strategy_forged"
    with pytest.raises(ValueError, match="identity does not match"):
        cycle._restore_checkpoint_candidates(
            checkpoint,
            expected_round=1,
            expected_candidate_ids=[seed.candidate_id],
            max_rounds=2,
        )


def test_checkpoint_restore_rejects_forged_ranking_identity_and_nonfinite_metrics():
    seed = candidate(90)
    checkpoint = {
        "round_result": {
            "round": 1,
            "candidate_ids": [seed.candidate_id],
            "experiment_ids": ["experiment-1"],
            "evidence_fingerprint": "sha256:" + "d" * 64,
            "ranking": [{
                "rank": 1,
                "candidate_id": seed.candidate_id,
                "market_id": "over_2_5",
                "brier_score": 0.2,
                "log_loss": 0.5,
                "comparison_benchmark": "league_prevalence",
                "familywise_adjusted_confidence_level": 0.95,
                "comparison_count": 2,
                "beats_benchmark_on_both_metrics_with_adjusted_intervals": False,
                "research_status": "candidate_research_rank_only",
                "experiment_id": "experiment-1",
                "evaluation_artifact_id": "evaluation_test",
                "evidence_fingerprint": "sha256:" + "e" * 64,
            }],
        },
        "next_candidates": [candidate(120, seed.candidate_id).to_dict()],
        "stop_reason": None,
    }

    checkpoint["round_result"]["ranking"][0]["experiment_id"] = "experiment-forged"
    with pytest.raises(ValueError, match="ranking experiment identity"):
        cycle._restore_checkpoint_candidates(
            checkpoint, expected_round=1,
            expected_candidate_ids=[seed.candidate_id], max_rounds=2,
        )

    checkpoint["round_result"]["ranking"][0]["experiment_id"] = "experiment-1"
    checkpoint["round_result"]["ranking"][0]["brier_score"] = float("nan")
    with pytest.raises(ValueError, match="finite and in range"):
        cycle._restore_checkpoint_candidates(
            checkpoint, expected_round=1,
            expected_candidate_ids=[seed.candidate_id], max_rounds=2,
        )


def test_checkpoint_restore_rejects_ranking_candidate_outside_evaluated_cohort():
    seed = candidate(90)
    other = candidate(95)
    checkpoint = {
        "round_result": {
            "round": 1,
            "candidate_ids": [seed.candidate_id],
            "experiment_ids": ["experiment-1"],
            "evidence_fingerprint": "sha256:" + "f" * 64,
            "ranking": [{
                "rank": 1,
                "candidate_id": other.candidate_id,
                "market_id": "over_2_5",
                "brier_score": 0.2,
                "log_loss": 0.5,
                "comparison_benchmark": "league_prevalence",
                "familywise_adjusted_confidence_level": 0.95,
                "comparison_count": 2,
                "beats_benchmark_on_both_metrics_with_adjusted_intervals": False,
                "research_status": "candidate_research_rank_only",
                "experiment_id": "experiment-1",
                "evaluation_artifact_id": "evaluation_test",
                "evidence_fingerprint": "sha256:" + "a" * 64,
            }],
        },
        "next_candidates": [candidate(120, seed.candidate_id).to_dict()],
        "stop_reason": None,
    }

    with pytest.raises(ValueError, match="ranking candidate identities"):
        cycle._restore_checkpoint_candidates(
            checkpoint, expected_round=1,
            expected_candidate_ids=[seed.candidate_id], max_rounds=2,
        )


def test_checkpoint_restore_rejects_inconsistent_or_reordered_cohort_rankings():
    first = candidate(90)
    second = candidate(95)

    def row(rank, item, experiment_id, brier, comparisons=4):
        return {
            "rank": rank,
            "candidate_id": item.candidate_id,
            "market_id": "over_2_5",
            "brier_score": brier,
            "log_loss": 0.5,
            "comparison_benchmark": "league_prevalence",
            "familywise_adjusted_confidence_level": 0.95,
            "comparison_count": comparisons,
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": False,
            "research_status": "candidate_research_rank_only",
            "experiment_id": experiment_id,
            "evaluation_artifact_id": f"evaluation_{rank}",
            "evidence_fingerprint": "sha256:" + str(rank) * 64,
        }

    checkpoint = {
        "round_result": {
            "round": 1,
            "candidate_ids": [first.candidate_id, second.candidate_id],
            "experiment_ids": ["experiment-1", "experiment-2"],
            "evidence_fingerprint": "sha256:" + "9" * 64,
            "ranking": [
                row(1, first, "experiment-1", 0.2),
                row(2, second, "experiment-2", 0.3),
            ],
        },
        "next_candidates": [candidate(120, first.candidate_id).to_dict()],
        "stop_reason": None,
    }

    checkpoint["round_result"]["ranking"][1]["comparison_count"] = 5
    with pytest.raises(ValueError, match="inconsistent cohort statistics"):
        cycle._restore_checkpoint_candidates(
            checkpoint, expected_round=1,
            expected_candidate_ids=[first.candidate_id, second.candidate_id], max_rounds=2,
        )

    checkpoint["round_result"]["ranking"][1]["comparison_count"] = 4
    checkpoint["round_result"]["ranking"].reverse()
    with pytest.raises(ValueError, match="ranking order"):
        cycle._restore_checkpoint_candidates(
            checkpoint, expected_round=1,
            expected_candidate_ids=[first.candidate_id, second.candidate_id], max_rounds=2,
        )

    checkpoint["round_result"]["ranking"].reverse()
    checkpoint["round_result"]["ranking"][0]["brier_score"] = 1.01
    with pytest.raises(ValueError, match="finite and in range"):
        cycle._restore_checkpoint_candidates(
            checkpoint, expected_round=1,
            expected_candidate_ids=[first.candidate_id, second.candidate_id], max_rounds=2,
        )


def test_checkpoint_resume_rederives_next_candidates_from_registry_evidence(monkeypatch):
    seed = candidate(90)
    child = candidate(120, seed.candidate_id)
    cycle_fingerprint = "sha256:" + "a" * 64
    checkpoint = {
        "round_result": {
            "round": 1,
            "candidate_ids": [seed.candidate_id],
            "experiment_ids": ["experiment-1"],
            "evidence_fingerprint": "sha256:" + "b" * 64,
            "ranking": [{
                "rank": 1,
                "candidate_id": seed.candidate_id,
                "market_id": "over_2_5",
                "brier_score": 0.2,
                "log_loss": 0.5,
                "comparison_benchmark": "league_prevalence",
                "familywise_adjusted_confidence_level": 0.95,
                "comparison_count": 2,
                "beats_benchmark_on_both_metrics_with_adjusted_intervals": False,
                "research_status": "candidate_research_rank_only",
                "experiment_id": "experiment-1",
                "evaluation_artifact_id": "evaluation_test",
                "evidence_fingerprint": "sha256:" + "c" * 64,
            }],
        },
        "next_candidates": [child.to_dict()],
        "stop_reason": None,
    }
    observed = {}

    def verify(registry, parents, cohort_result, code_version, *, max_candidates):
        observed["parents"] = parents
        observed["cohort"] = cohort_result
        observed["code_version"] = code_version
        observed["max_candidates"] = max_candidates
        return (child,)

    monkeypatch.setattr(cycle, "generate_refined_candidates_from_registered_cohort", verify)
    cycle._verify_checkpoint_refinement(
        object(), (seed,), checkpoint, (child,),
        cycle_fingerprint=cycle_fingerprint,
        round_index=1,
        max_candidates=25,
    )

    assert observed["parents"] == (seed,)
    assert observed["cohort"]["experiment_ids"] == ["experiment-1"]
    assert observed["cohort"]["market_id"] == "over_2_5"
    assert observed["cohort"]["promotion_eligible"] is False
    assert observed["cohort"]["deployment_authorized"] is False
    assert observed["code_version"] == f"research-cycle:{cycle_fingerprint}:round-2"
    assert observed["max_candidates"] == 25


def test_checkpoint_resume_rejects_candidates_not_reproduced_by_registry_evidence(monkeypatch):
    seed = candidate(90)
    stored_child = candidate(120, seed.candidate_id)
    forged_child = candidate(150, seed.candidate_id)
    checkpoint = {
        "round_result": {
            "round": 1,
            "candidate_ids": [seed.candidate_id],
            "experiment_ids": ["experiment-1"],
            "evidence_fingerprint": "sha256:" + "d" * 64,
            "ranking": [{
                "rank": 1,
                "candidate_id": seed.candidate_id,
                "market_id": "over_2_5",
                "brier_score": 0.2,
                "log_loss": 0.5,
                "comparison_benchmark": "league_prevalence",
                "familywise_adjusted_confidence_level": 0.95,
                "comparison_count": 2,
                "beats_benchmark_on_both_metrics_with_adjusted_intervals": False,
                "research_status": "candidate_research_rank_only",
                "experiment_id": "experiment-1",
                "evaluation_artifact_id": "evaluation_test",
                "evidence_fingerprint": "sha256:" + "e" * 64,
            }],
        },
        "next_candidates": [stored_child.to_dict()],
        "stop_reason": None,
    }
    monkeypatch.setattr(
        cycle,
        "generate_refined_candidates_from_registered_cohort",
        lambda *args, **kwargs: (forged_child,),
    )

    with pytest.raises(ValueError, match="registry-verified refinement"):
        cycle._verify_checkpoint_refinement(
            object(), (seed,), checkpoint, (stored_child,),
            cycle_fingerprint="sha256:" + "a" * 64,
            round_index=1,
            max_candidates=25,
        )


def test_checkpoint_recovery_binds_ranking_to_registry_artifact_and_frozen_manifest():
    import hashlib
    import json

    seed = candidate(90)
    evidence = {
        "candidate_id": seed.candidate_id,
        "market_id": seed.market_id,
        "metrics": {"candidate": {"sample_size": 12, "brier_score": 0.21, "log_loss": 0.61}},
        "folds": [{
            "fit_cutoff_utc": (BASE + timedelta(days=1)).isoformat().replace("+00:00", "Z"),
            "evaluation_start_utc": (BASE + timedelta(days=2)).isoformat().replace("+00:00", "Z"),
            "evaluation_end_utc": (BASE + timedelta(days=3)).isoformat().replace("+00:00", "Z"),
            "evaluation_sample_size": 12,
            "metrics": {
                "candidate": {"sample_size": 12, "brier_score": 0.21, "log_loss": 0.61},
                "league_prevalence": {"sample_size": 12, "brier_score": 0.24, "log_loss": 0.68},
            },
        }],
        "paired_deltas": {"league_prevalence": {
            "brier_score_delta_confidence_interval": {"upper": -0.01},
            "log_loss_delta_confidence_interval": {"upper": -0.02},
        }},
        "promotion_eligible": False,
        "status": "registered_cohort_research_only",
    }
    fingerprint = cycle.compute_evidence_fingerprint({
        key: value for key, value in evidence.items()
        if key not in {"status", "promotion_eligible"}
    })
    evidence["evidence_fingerprint"] = fingerprint
    experiment_id = "experiment-recovery-1"
    artifact_id = "evaluation_" + hashlib.sha256(
        json.dumps(
            {"experiment_id": experiment_id, "evidence": evidence},
            sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()[:24]
    cycle_inputs = {
        "dataset_fingerprint": "sha256:" + "a" * 64,
        "feature_version": "features:v1",
        "fit_cutoff_utc": (BASE + timedelta(days=1)).isoformat(),
        "folds": [{
            "fit_cutoff_utc": (BASE + timedelta(days=1)).isoformat(),
            "start_utc": (BASE + timedelta(days=2)).isoformat(),
            "end_utc": (BASE + timedelta(days=3)).isoformat(),
        }],
        "champion_candidate_id": None,
        "holdout_id": "sealed-v1",
        "policy_version": "research-v1",
        "evaluated_at_utc": (BASE + timedelta(days=5)).isoformat(),
    }
    manifest = {
        key: value for key, value in cycle_inputs.items()
        if key not in {"folds", "champion_candidate_id"}
    }
    manifest.update({
        "fit_cutoff_utc": cycle_inputs["fit_cutoff_utc"].replace("+00:00", "Z"),
        "evaluation_windows": [{
            "start_utc": cycle_inputs["folds"][0]["start_utc"].replace("+00:00", "Z"),
            "end_utc": cycle_inputs["folds"][0]["end_utc"].replace("+00:00", "Z"),
        }],
        "fold_fit_cutoffs_utc": [
            cycle_inputs["folds"][0]["fit_cutoff_utc"].replace("+00:00", "Z")
        ],
        "benchmark_ids": ["league_prevalence"],
        "metric_names": ["brier_score", "log_loss"],
    })
    stored = {
        "status": "evaluated",
        "candidate_id": seed.candidate_id,
        "market_id": seed.market_id,
        "manifest": manifest,
        "fold_comparisons": [{
            "fold_index": 0,
            "benchmark_id": "league_prevalence",
            "sample_size": 12,
            "candidate_log_loss": 0.61,
            "candidate_brier_score": 0.21,
            "benchmark_log_loss": 0.68,
            "benchmark_brier_score": 0.24,
            "evaluated_at_utc": (BASE + timedelta(days=5)).isoformat().replace("+00:00", "Z"),
        }],
        "evaluation_artifact": {
            "artifact_id": artifact_id,
            "evidence_fingerprint": fingerprint,
            "evidence": evidence,
        },
    }

    class RegistryStub:
        def get(self, requested_id):
            assert requested_id == experiment_id
            return stored

    round_result = {
        "experiment_ids": [experiment_id],
        "ranking": [{
            "rank": 1,
            "candidate_id": seed.candidate_id,
            "market_id": seed.market_id,
            "brier_score": 0.21,
            "comparison_benchmark": "league_prevalence",
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": True,
            "log_loss": 0.61,
            "experiment_id": experiment_id,
            "evaluation_artifact_id": artifact_id,
            "evidence_fingerprint": fingerprint,
        }],
    }
    cycle._verify_checkpoint_registry_evidence(
        RegistryStub(), round_result,
        expected_candidate_ids=[seed.candidate_id],
        cycle_inputs=cycle_inputs,
    )

    round_result["ranking"][0]["comparison_benchmark"] = "champion"
    with pytest.raises(ValueError, match="not part of the frozen manifest"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )
    round_result["ranking"][0]["comparison_benchmark"] = "league_prevalence"

    round_result["ranking"][0]["evidence_fingerprint"] = "sha256:" + "f" * 64
    with pytest.raises(ValueError, match="ranking does not match"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )

    round_result["ranking"][0]["evidence_fingerprint"] = fingerprint
    # Recovery must reject tampering in the persisted registry record itself.
    stored["evaluation_artifact"]["evidence"]["metrics"]["candidate"]["brier_score"] = 0.99
    with pytest.raises(ValueError, match="failed SHA-256"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )
    stored["evaluation_artifact"]["evidence"]["metrics"]["candidate"]["brier_score"] = 0.21

    stored["manifest"]["evaluation_windows"][0]["end_utc"] = "2025-01-05T00:00:00Z"
    with pytest.raises(ValueError, match="frozen cycle inputs"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )
    stored["manifest"]["evaluation_windows"][0]["end_utc"] = (
        cycle_inputs["folds"][0]["end_utc"].replace("+00:00", "Z")
    )

    stored["evaluation_artifact"]["artifact_id"] = "evaluation_" + "0" * 24
    with pytest.raises(ValueError, match="artifact identity failed"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )
    stored["evaluation_artifact"]["artifact_id"] = artifact_id

    stored["manifest"]["feature_version"] = "features:tampered"
    with pytest.raises(ValueError, match="manifest differs"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )
    stored["manifest"]["feature_version"] = "features:v1"

    stored["candidate_id"] = "candidate:tampered"
    with pytest.raises(ValueError, match="candidate identity differs"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )

    stored["candidate_id"] = seed.candidate_id
    round_result["ranking"][0]["brier_score"] = 0.99
    with pytest.raises(ValueError, match="ranking does not match"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )

    round_result["ranking"][0]["brier_score"] = 0.21
    round_result["ranking"][0]["beats_benchmark_on_both_metrics_with_adjusted_intervals"] = False
    with pytest.raises(ValueError, match="ranking does not match"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )

    round_result["ranking"][0]["beats_benchmark_on_both_metrics_with_adjusted_intervals"] = True

    def refresh_artifact_identity():
        evidence = stored["evaluation_artifact"]["evidence"]
        evidence["evidence_fingerprint"] = cycle.compute_evidence_fingerprint(
            {key: value for key, value in evidence.items() if key not in {"evidence_fingerprint", "status", "promotion_eligible"}}
        )
        refreshed_id = "evaluation_" + hashlib.sha256(
            json.dumps(
                {"experiment_id": experiment_id, "evidence": evidence},
                sort_keys=True, separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()[:24]
        stored["evaluation_artifact"]["artifact_id"] = refreshed_id
        stored["evaluation_artifact"]["evidence_fingerprint"] = evidence["evidence_fingerprint"]
        round_result["ranking"][0]["evaluation_artifact_id"] = refreshed_id
        round_result["ranking"][0]["evidence_fingerprint"] = evidence["evidence_fingerprint"]

    stored["evaluation_artifact"]["evidence"]["folds"][0]["evaluation_end_utc"] = "2099-12-31T23:59:59Z"
    refresh_artifact_identity()
    with pytest.raises(ValueError, match="fold metadata differs"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )
    stored["evaluation_artifact"]["evidence"]["folds"][0]["evaluation_end_utc"] = "2025-01-04T00:00:00Z"
    refresh_artifact_identity()

    stored["evaluation_artifact"]["evidence"]["folds"][0]["evaluation_sample_size"] = 11
    refresh_artifact_identity()
    with pytest.raises(ValueError, match="sample size differs"):
        cycle._verify_checkpoint_registry_evidence(
            RegistryStub(), round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )


def test_checkpoint_recovery_verifies_real_append_only_registry_records():
    registry = ExperimentRegistry()
    seed = candidate(90)
    fit_cutoff = BASE + timedelta(days=1)
    window_start = BASE + timedelta(days=2)
    window_end = BASE + timedelta(days=3)
    evaluated_at = BASE + timedelta(days=5)
    cycle_inputs = {
        "dataset_fingerprint": "sha256:" + "a" * 64,
        "feature_version": "features:v1",
        "fit_cutoff_utc": fit_cutoff.isoformat(),
        "folds": [{
            "fit_cutoff_utc": fit_cutoff.isoformat(),
            "start_utc": window_start.isoformat(),
            "end_utc": window_end.isoformat(),
        }],
        "champion_candidate_id": None,
        "holdout_id": "sealed-v1",
        "policy_version": "research-v1",
        "evaluated_at_utc": (BASE + timedelta(days=5)).isoformat(),
    }
    manifest = ExperimentManifest(
        candidate=seed,
        dataset_fingerprint=cycle_inputs["dataset_fingerprint"],
        feature_version=cycle_inputs["feature_version"],
        fit_cutoff_utc=fit_cutoff,
        evaluation_windows=((window_start, window_end),),
        fold_fit_cutoffs_utc=(fit_cutoff,),
        benchmark_ids=("league_prevalence",),
        metric_names=("brier_score", "log_loss"),
        holdout_id="sealed-v1",
        policy_version="research-v1",
    )
    experiment_id = registry.register(manifest, created_at_utc=BASE)
    registry.record_fold_comparison(
        experiment_id,
        FoldComparison(
            fold_index=0,
            benchmark_id="league_prevalence",
            sample_size=12,
            candidate_log_loss=0.61,
            candidate_brier_score=0.21,
            benchmark_log_loss=0.68,
            benchmark_brier_score=0.24,
            evaluated_at_utc=evaluated_at,
        ),
    )
    evidence = {
        "candidate_id": seed.candidate_id,
        "market_id": seed.market_id,
        "metrics": {"candidate": {"sample_size": 12, "brier_score": 0.21, "log_loss": 0.61}},
        "folds": [{
            "fit_cutoff_utc": fit_cutoff.isoformat().replace("+00:00", "Z"),
            "evaluation_start_utc": window_start.isoformat().replace("+00:00", "Z"),
            "evaluation_end_utc": window_end.isoformat().replace("+00:00", "Z"),
            "evaluation_sample_size": 12,
            "metrics": {
                "candidate": {"sample_size": 12, "brier_score": 0.21, "log_loss": 0.61},
                "league_prevalence": {"sample_size": 12, "brier_score": 0.24, "log_loss": 0.68},
            },
        }],
        "paired_deltas": {"league_prevalence": {
            "brier_score_delta_confidence_interval": {"upper": -0.01},
            "log_loss_delta_confidence_interval": {"upper": -0.02},
        }},
        "promotion_eligible": False,
        "status": "registered_cohort_research_only",
    }
    evidence["evidence_fingerprint"] = cycle.compute_evidence_fingerprint({
        key: value for key, value in evidence.items()
        if key not in {"status", "promotion_eligible"}
    })
    artifact_id = registry.record_evaluation_artifact(
        experiment_id, evidence, recorded_at_utc=evaluated_at
    )
    registry.record_event(
        experiment_id,
        "evaluated",
        actor="research-runner",
        note="complete research evaluation persisted",
        occurred_at_utc=datetime.now(timezone.utc) + timedelta(seconds=1),
    )
    round_result = {
        "experiment_ids": [experiment_id],
        "ranking": [{
            "rank": 1,
            "candidate_id": seed.candidate_id,
            "market_id": seed.market_id,
            "brier_score": 0.21,
            "comparison_benchmark": "league_prevalence",
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": True,
            "log_loss": 0.61,
            "experiment_id": experiment_id,
            "evaluation_artifact_id": artifact_id,
            "evidence_fingerprint": evidence["evidence_fingerprint"],
        }],
    }

    cycle._verify_checkpoint_registry_evidence(
        registry,
        round_result,
        expected_candidate_ids=[seed.candidate_id],
        cycle_inputs=cycle_inputs,
    )

    class AlteredFoldLedger:
        def get(self, requested_id):
            stored = registry.get(requested_id)
            stored["fold_comparisons"][0]["candidate_brier_score"] = 0.99
            return stored

    with pytest.raises(ValueError, match="fold comparison differs"):
        cycle._verify_checkpoint_registry_evidence(
            AlteredFoldLedger(),
            round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=cycle_inputs,
        )

    altered_inputs = {
        **cycle_inputs,
        "folds": [{
            **cycle_inputs["folds"][0],
            "end_utc": (window_end + timedelta(days=1)).isoformat(),
        }],
    }
    with pytest.raises(ValueError, match="frozen cycle inputs"):
        cycle._verify_checkpoint_registry_evidence(
            registry,
            round_result,
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs=altered_inputs,
        )
    registry.close()


def test_checkpoint_registry_verification_rejects_malformed_experiment_ids():
    seed = candidate(90)
    registry = ExperimentRegistry()
    with pytest.raises(ValueError, match="experiment identities"):
        cycle._verify_checkpoint_registry_evidence(
            registry,
            {"experiment_ids": [{}], "ranking": []},
            expected_candidate_ids=[seed.candidate_id],
            cycle_inputs={},
        )
    registry.close()

def test_expired_worker_result_is_rejected_after_lease_takeover(tmp_path):
    import time
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    journal = ResearchCycleJournal(tmp_path / "lease-takeover.sqlite3")
    cycle_id = "cycle-lease-takeover"
    now = datetime.now(UTC)
    journal.create_or_get_cycle(cycle_id, {"policy_version": "test-v1"}, now_utc=now)
    journal.acquire_lease(cycle_id, "worker-a", now_utc=now, lease_seconds=1)

    def evaluation_with_takeover():
        # Simulate recovery after worker A's lease has expired. Worker B owns
        # the cycle before A's long-running evaluation returns.
        journal.acquire_lease(
            cycle_id, "worker-b", now_utc=now + timedelta(seconds=2),
            lease_seconds=30,
        )
        time.sleep(0.5)
        return {"result": "stale-worker-output"}

    with pytest.raises(RuntimeError, match="heartbeat failed"):
        cycle._run_with_cycle_heartbeat(
            journal, cycle_id, "worker-a", 1, evaluation_with_takeover,
        )

    current = journal.get_cycle(cycle_id)
    assert current["lease_owner"] == "worker-b"
    assert current["status"] == "running"
    with pytest.raises(RuntimeError, match="valid worker lease"):
        journal.append_round(
            cycle_id, 1, {"result": "stale-worker-output"},
            owner_id="worker-a", now_utc=now + timedelta(seconds=2, milliseconds=600),
        )
    with pytest.raises(RuntimeError, match="only the lease owner"):
        journal.finish(
            cycle_id, owner_id="worker-a", status="completed",
            stop_reason="", now_utc=now + timedelta(seconds=2, milliseconds=600),
        )

    journal.append_round(
        cycle_id, 1, {"result": "worker-b-output"},
        owner_id="worker-b", now_utc=now + timedelta(seconds=2, milliseconds=700),
    )
    assert journal.get_round(cycle_id, 1)["checkpoint"] == {"result": "worker-b-output"}


def test_concurrent_workers_cannot_both_acquire_the_same_live_cycle_lease(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier

    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    journal = ResearchCycleJournal(tmp_path / "concurrent-lease.sqlite3")
    now = datetime.now(UTC)
    cycle_id = "cycle-concurrent-acquire"
    journal.create_or_get_cycle(cycle_id, {"policy_version": "test-v1"}, now_utc=now)
    start = Barrier(2)

    def acquire(owner_id):
        start.wait(timeout=5)
        try:
            journal.acquire_lease(
                cycle_id, owner_id, now_utc=now, lease_seconds=30,
            )
            return ("acquired", owner_id)
        except RuntimeError as exc:
            return ("rejected", str(exc))

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(acquire, ("worker-a", "worker-b")))

    assert sum(result[0] == "acquired" for result in outcomes) == 1
    assert sum(result[0] == "rejected" for result in outcomes) == 1
    assert next(result[1] for result in outcomes if result[0] == "acquired") == (
        journal.get_cycle(cycle_id)["lease_owner"]
    )
    assert "held by another worker" in next(
        result[1] for result in outcomes if result[0] == "rejected"
    )


def test_interrupted_worker_lease_blocks_takeover_until_expiry_then_allows_recovery(tmp_path):
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    journal = ResearchCycleJournal(tmp_path / "interrupted-worker-recovery.sqlite3")
    cycle_id = "cycle-interrupted-worker"
    started = datetime.now(UTC)
    journal.create_or_get_cycle(cycle_id, {"policy_version": "test-v1"}, now_utc=started)
    journal.acquire_lease(cycle_id, "worker-a", now_utc=started, lease_seconds=10)

    # A worker crash leaves the durable lease in place; a second worker must
    # not overlap the first worker's still-valid ownership window.
    with pytest.raises(RuntimeError, match="held by another worker"):
        journal.acquire_lease(
            cycle_id, "worker-b",
            now_utc=started + timedelta(seconds=9), lease_seconds=10,
        )

    recovered = journal.acquire_lease(
        cycle_id, "worker-b",
        now_utc=started + timedelta(seconds=10), lease_seconds=10,
    )
    assert recovered["lease_owner"] == "worker-b"
    assert recovered["status"] == "running"

    # The expired worker cannot renew, append, or finish after takeover.
    with pytest.raises(RuntimeError, match="live research cycle lease"):
        journal.renew_lease(
            cycle_id, "worker-a",
            now_utc=started + timedelta(seconds=10, milliseconds=1),
            lease_seconds=10,
        )
    with pytest.raises(RuntimeError, match="valid worker lease"):
        journal.append_round(
            cycle_id, 1, {"result": "stale"},
            owner_id="worker-a",
            now_utc=started + timedelta(seconds=10, milliseconds=1),
        )
    with pytest.raises(RuntimeError, match="only the lease owner"):
        journal.finish(
            cycle_id, owner_id="worker-a", status="failed",
            stop_reason="stale worker", now_utc=started + timedelta(seconds=10, milliseconds=1),
        )


def test_journal_detects_checkpoint_payload_tampering_after_storage(tmp_path):
    import sqlite3

    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    database = tmp_path / "tampered-checkpoint.sqlite3"
    journal = ResearchCycleJournal(database)
    cycle_id = "cycle-checkpoint-tamper"
    now = datetime.now(UTC)
    journal.create_or_get_cycle(cycle_id, {"policy_version": "test-v1"}, now_utc=now)
    journal.acquire_lease(cycle_id, "worker-a", now_utc=now, lease_seconds=30)
    journal.append_round(
        cycle_id, 1, {"result": "original"},
        owner_id="worker-a", now_utc=now,
    )

    # Simulate out-of-band database modification by an actor able to alter
    # the SQLite schema. The stored digest must still detect changed payload.
    with sqlite3.connect(database) as db:
        db.execute("DROP TRIGGER research_cycle_rounds_no_update")
        db.execute(
            "UPDATE research_cycle_rounds SET checkpoint_json=? "
            "WHERE cycle_id=? AND round_index=1",
            ('{"result":"tampered"}', cycle_id),
        )

    with pytest.raises(ValueError, match="SHA-256 verification failed"):
        journal.get_round(cycle_id, 1)


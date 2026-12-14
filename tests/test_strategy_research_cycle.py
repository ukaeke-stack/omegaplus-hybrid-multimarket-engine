from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy import research_cycle as cycle
from omegaplus_engine.strategy.contracts import StrategyCandidate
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
            "ranking": [],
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


def test_durable_cycle_heartbeat_covers_refinement_and_checkpoint_writes(monkeypatch, tmp_path):
    import time
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    registry = ExperimentRegistry()
    journal = ResearchCycleJournal(tmp_path / "full-round-heartbeat.sqlite3")
    seed = candidate(90)
    child = candidate(120, seed.candidate_id)
    renewal_times = []
    original_renew = journal.renew_lease
    original_append = journal.append_round

    def tracked_renew(*args, **kwargs):
        renewal_times.append(kwargs["now_utc"])
        return original_renew(*args, **kwargs)

    def slow_append(*args, **kwargs):
        time.sleep(1.2)
        return original_append(*args, **kwargs)

    def evaluate(*args, **kwargs):
        return {
            "experiment_ids": ["full-round-experiment"],
            "evidence_fingerprint": "sha256:" + "9" * 64,
            "ranking": [],
            "promotion_eligible": False,
            "deployment_authorized": False,
        }

    def slow_refine(*args, **kwargs):
        time.sleep(1.2)
        return (child,)

    monkeypatch.setattr(journal, "renew_lease", tracked_renew)
    monkeypatch.setattr(journal, "append_round", slow_append)
    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", evaluate)
    monkeypatch.setattr(cycle, "generate_refined_candidates_from_registered_cohort", slow_refine)

    options = kwargs(registry, max_rounds=2)
    options.update(journal=journal, worker_id="full-round-worker", lease_seconds=1)
    result = cycle.run_bounded_research_cycle(**options)

    assert result["rounds_completed"] == 2
    assert len(renewal_times) >= 6
    assert journal.get_cycle(result["research_cycle_fingerprint"])["status"] == "completed"
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["production_model_changed"] is False
    registry.close()


def test_full_round_aborts_before_checkpoint_when_heartbeat_fails_during_refinement(monkeypatch, tmp_path):
    import threading
    import time
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    registry = ExperimentRegistry()
    journal = ResearchCycleJournal(tmp_path / "refinement-heartbeat-failure.sqlite3")
    cycle_ids = []
    original_create = journal.create_or_get_cycle
    original_append = journal.append_round
    append_calls = []
    renewal_failed = threading.Event()

    def capture_cycle(cycle_id, manifest, **options):
        cycle_ids.append(cycle_id)
        return original_create(cycle_id, manifest, **options)

    def fail_renewal(*args, **options):
        renewal_failed.set()
        raise RuntimeError("simulated renewal outage")

    def evaluate(*args, **options):
        return {
            "experiment_ids": ["evaluated-before-renewal-failure"],
            "evidence_fingerprint": "sha256:" + "8" * 64,
            "ranking": [],
            "promotion_eligible": False,
            "deployment_authorized": False,
        }

    def slow_refine(*args, **options):
        time.sleep(0.7)
        return (candidate(120, candidate(90).candidate_id),)

    def track_append(*args, **options):
        append_calls.append(True)
        return original_append(*args, **options)

    monkeypatch.setattr(journal, "create_or_get_cycle", capture_cycle)
    monkeypatch.setattr(journal, "renew_lease", fail_renewal)
    monkeypatch.setattr(journal, "append_round", track_append)
    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", evaluate)
    monkeypatch.setattr(cycle, "generate_refined_candidates_from_registered_cohort", slow_refine)

    options = kwargs(registry, max_rounds=2)
    options.update(journal=journal, worker_id="refinement-worker", lease_seconds=1)
    with pytest.raises(RuntimeError, match="heartbeat failed"):
        cycle.run_bounded_research_cycle(**options)

    assert renewal_failed.is_set()
    assert append_calls == []
    assert len(cycle_ids) == 1
    stored = journal.get_cycle(cycle_ids[0])
    assert stored["status"] == "running"
    assert journal.list_rounds(cycle_ids[0]) == []
    registry.close()

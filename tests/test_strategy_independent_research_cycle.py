from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy import independent_research_cycle as cycle

UTC = timezone.utc
# Keep synthetic evaluation timestamps after real-time registry creation timestamps.
BASE = datetime(2035, 1, 1, tzinfo=UTC)


def candidate(half_life: int, parent: str | None = None) -> StrategyCandidate:
    return StrategyCandidate(
        "over_2_5", "poisson_decay",
        {"half_life_days": half_life, "prior_strength": 8},
        "test:independent-cycle", f"Candidate {half_life}",
        parent_strategy_id=parent,
    )


def match(match_id: str, day: int) -> MatchRecord:
    kickoff = BASE + timedelta(days=day)
    return MatchRecord(
        match_id=match_id, kickoff_utc=kickoff, competition="League A",
        home_team="Home", away_team="Away", home_goals=2, away_goals=1,
        source="provider-a", retrieved_at_utc=kickoff + timedelta(hours=3),
    )


def dataset(day: int, holdout: str):
    kickoff = BASE + timedelta(days=day)
    # Each fold needs at least one leakage-safe training row before its cutoff
    # and one distinct settled fixture inside its evaluation window.
    matches = (
        match(f"training-{day}", day - 2),
        match(f"fixture-{day}", day),
    )
    fold = EvaluationFold(
        f"fold-{day}",
        kickoff - timedelta(days=1),
        kickoff,
        kickoff + timedelta(days=1),
    )
    fingerprint = cycle._canonical_dataset_fingerprint(matches)
    return cycle.ResearchRoundDataset(
        matches=matches, folds=(fold,), dataset_fingerprint=fingerprint,
        feature_version="features:v1",
        fit_cutoff_utc=fold.fit_cutoff_utc,
        holdout_id=holdout, policy_version="policy:v1",
        evaluated_at_utc=fold.evaluation_end_utc + timedelta(hours=1),
    )


def test_round_validation_rejects_fixture_reuse_and_nonchronological_windows():
    first = dataset(1, "holdout-1")
    later = dataset(10, "holdout-2")
    reused = cycle.ResearchRoundDataset(
        matches=first.matches, folds=later.folds,
        dataset_fingerprint=first.dataset_fingerprint,
        feature_version="features:v1", fit_cutoff_utc=later.fit_cutoff_utc,
        holdout_id="holdout-2", policy_version="policy:v1",
        evaluated_at_utc=later.evaluated_at_utc,
    )
    with pytest.raises(ValueError, match="fixture IDs"):
        cycle._validate_rounds((first, reused))
    with pytest.raises(ValueError, match="strictly later"):
        cycle._validate_rounds((later, first))


def test_round_validation_rejects_forged_dataset_fingerprint():
    first = dataset(1, "holdout-1")
    forged = cycle.ResearchRoundDataset(
        matches=first.matches, folds=first.folds,
        dataset_fingerprint="sha256:" + "0" * 64,
        feature_version=first.feature_version, fit_cutoff_utc=first.fit_cutoff_utc,
        holdout_id=first.holdout_id, policy_version=first.policy_version,
        evaluated_at_utc=first.evaluated_at_utc,
    )
    with pytest.raises(ValueError, match="does not match fixture content"):
        cycle._validate_rounds((forged,))


def test_independent_cycle_evaluates_child_on_a_distinct_later_partition(monkeypatch):
    registry = ExperimentRegistry()
    parent = candidate(90)
    child = candidate(120, parent.candidate_id)
    first, second = dataset(1, "holdout-1"), dataset(10, "holdout-2")
    calls = []

    def evaluate(current, matches, folds, active_registry, **options):
        calls.append({
            "candidate_ids": tuple(item.candidate_id for item in current),
            "fixture_ids": tuple(item.match_id for item in matches),
            "fingerprint": options["dataset_fingerprint"],
            "holdout": options["holdout_id"],
        })
        return {
            "experiment_ids": [f"exp-{len(calls)}"],
            "evidence_fingerprint": f"sha256:{len(calls):064d}",
            "ranking": [],
            "promotion_eligible": False,
            "deployment_authorized": False,
        }

    def refine(active_registry, parents, cohort, code_version, *, max_candidates):
        assert parents == (parent,)
        assert cohort["promotion_eligible"] is False
        return (child,)

    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", evaluate)
    monkeypatch.setattr(cycle, "generate_refined_candidates_from_registered_cohort", refine)
    result = cycle.run_independent_research_cycles(registry, (parent,), (first, second))

    assert calls[0]["candidate_ids"] == (parent.candidate_id,)
    assert calls[1]["candidate_ids"] == (child.candidate_id,)
    assert calls[0]["fixture_ids"] != calls[1]["fixture_ids"]
    assert calls[0]["fingerprint"] != calls[1]["fingerprint"]
    assert calls[0]["holdout"] != calls[1]["holdout"]
    assert result["rounds_completed"] == 2
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["production_model_changed"] is False
    registry.close()


def test_independent_cycle_refuses_promotion_claim(monkeypatch):
    registry = ExperimentRegistry()
    first = dataset(1, "holdout-1")
    monkeypatch.setattr(
        cycle, "run_registered_candidate_cohort",
        lambda *args, **kwargs: {"promotion_eligible": True, "deployment_authorized": False},
    )
    with pytest.raises(ValueError, match="research-only authorization boundary"):
        cycle.run_independent_research_cycles(registry, (candidate(90),), (first,))
    registry.close()


def test_independent_cycle_resumes_after_interrupted_later_round(tmp_path, monkeypatch):
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    registry = ExperimentRegistry()
    journal = ResearchCycleJournal(tmp_path / "independent-cycles.sqlite3")
    parent = candidate(90)
    child = candidate(120, parent.candidate_id)
    first, second = dataset(1, "holdout-1"), dataset(10, "holdout-2")
    calls = []

    def evaluate(current, matches, folds, active_registry, **options):
        calls.append(tuple(item.candidate_id for item in current))
        if len(calls) == 2:
            raise RuntimeError("simulated interruption before round two checkpoint")
        return {
            "experiment_ids": ["exp-first"],
            "evidence_fingerprint": "sha256:" + "1" * 64,
            "ranking": [],
            "promotion_eligible": False,
            "deployment_authorized": False,
        }

    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", evaluate)
    monkeypatch.setattr(
        cycle, "generate_refined_candidates_from_registered_cohort",
        lambda *args, **kwargs: (child,),
    )
    kwargs = {"journal": journal, "worker_id": "worker-a"}
    with pytest.raises(RuntimeError, match="simulated interruption"):
        cycle.run_independent_research_cycles(registry, (parent,), (first, second), **kwargs)

    with journal._connect() as db:
        cycles = db.execute("SELECT cycle_id FROM research_cycles").fetchall()
    assert len(cycles) == 1
    cycle_id = cycles[0]["cycle_id"]
    checkpointed = journal.list_rounds(cycle_id)
    assert len(checkpointed) == 1
    assert checkpointed[0]["checkpoint"]["next_candidates"][0]["candidate_id"] == child.candidate_id

    journal.release_lease(cycle_id, owner_id="worker-a", now_utc=datetime.now(UTC))
    result = cycle.run_independent_research_cycles(registry, (parent,), (first, second), **kwargs)

    assert calls[0] == (parent.candidate_id,)
    assert calls[1:] == [(child.candidate_id,), (child.candidate_id,)]
    assert result["rounds_completed"] == 2
    assert result["resumed_from_round"] == 1
    assert journal.get_cycle(cycle_id)["status"] == "completed"
    assert len(journal.list_rounds(cycle_id)) == 2
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["production_model_changed"] is False
    registry.close()

def test_retry_after_registered_cohort_before_checkpoint_is_idempotent(tmp_path, monkeypatch):
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    registry = ExperimentRegistry()
    journal = ResearchCycleJournal(tmp_path / "registration-checkpoint-gap.sqlite3")
    first = dataset(1, "holdout-registration-gap")
    original_append = journal.append_round
    failures = {"remaining": 1}

    def fail_once_after_cohort_registration(*args, **kwargs):
        if failures["remaining"]:
            failures["remaining"] -= 1
            raise RuntimeError("simulated crash after cohort registration")
        return original_append(*args, **kwargs)

    monkeypatch.setattr(journal, "append_round", fail_once_after_cohort_registration)
    kwargs = {"journal": journal, "worker_id": "worker-registration-gap"}

    with pytest.raises(RuntimeError, match="after cohort registration"):
        cycle.run_independent_research_cycles(
            registry, (candidate(90),), (first,), **kwargs
        )

    registered_after_failure = registry.list_experiments()
    assert len(registered_after_failure) == 1
    experiment_id = registered_after_failure[0]["experiment_id"]
    evidence_before_retry = registry.get(experiment_id)
    assert evidence_before_retry["status"] == "evaluated"
    assert evidence_before_retry["evaluation_artifact"] is not None
    assert len(evidence_before_retry["fold_comparisons"]) == 1

    # The cycle ID is deterministic; locate it through the durable journal.
    with journal._connect() as db:
        cycle_ids = [row["cycle_id"] for row in db.execute(
            "SELECT cycle_id FROM research_cycles"
        ).fetchall()]
    assert len(cycle_ids) == 1
    cycle_id = cycle_ids[0]
    journal.release_lease(
        cycle_id, owner_id="worker-registration-gap",
        now_utc=datetime.now(UTC),
    )

    result = cycle.run_independent_research_cycles(
        registry, (candidate(90),), (first,), **kwargs
    )
    registered_after_retry = registry.list_experiments()
    evidence_after_retry = registry.get(experiment_id)
    assert len(registered_after_retry) == 1
    assert evidence_after_retry["status"] == "evaluated"
    assert evidence_after_retry["evaluation_artifact"] == evidence_before_retry["evaluation_artifact"]
    assert evidence_after_retry["fold_comparisons"] == evidence_before_retry["fold_comparisons"]
    assert result["rounds_completed"] == 1
    assert result["resumed_from_round"] == 0
    assert len(journal.list_rounds(cycle_id)) == 1
    assert journal.get_cycle(cycle_id)["status"] == "completed"
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["production_model_changed"] is False
    registry.close()



def test_durable_cycle_renews_lease_during_long_cohort_evaluation(tmp_path, monkeypatch):
    import time
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    registry = ExperimentRegistry()
    journal = ResearchCycleJournal(tmp_path / "heartbeat.sqlite3")
    first = dataset(1, "heartbeat-holdout")

    def slow_cohort(*args, **kwargs):
        time.sleep(1.4)
        return {
            "experiment_ids": ["exp-heartbeat"],
            "evidence_fingerprint": "sha256:" + "2" * 64,
            "ranking": [],
            "promotion_eligible": False,
            "deployment_authorized": False,
        }

    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", slow_cohort)
    result = cycle.run_independent_research_cycles(
        registry, (candidate(90),), (first,), journal=journal,
        worker_id="heartbeat-worker", lease_seconds=1,
    )
    assert result["rounds_completed"] == 1
    with journal._connect() as db:
        row = db.execute("SELECT status, lease_owner FROM research_cycles").fetchone()
    assert row["status"] == "completed"
    assert row["lease_owner"] is None
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["production_model_changed"] is False
    registry.close()


def test_cycle_scope_separates_hypothesis_approval_identities(monkeypatch):
    registry = ExperimentRegistry()
    first = dataset(1, "scope-holdout")

    def cohort(*args, **kwargs):
        return {
            "experiment_ids": [], "evidence_fingerprint": "sha256:" + "3" * 64,
            "ranking": [], "promotion_eligible": False,
            "deployment_authorized": False,
        }

    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", cohort)
    first_result = cycle.run_independent_research_cycles(
        registry, (candidate(90),), (first,),
        cycle_scope={"hypothesis_id": "hypothesis-a", "approval_event_id": "approval-1"},
    )
    second_result = cycle.run_independent_research_cycles(
        registry, (candidate(90),), (first,),
        cycle_scope={"hypothesis_id": "hypothesis-a", "approval_event_id": "approval-2"},
    )
    assert first_result["research_cycle_fingerprint"] != second_result["research_cycle_fingerprint"]
    assert first_result["promotion_eligible"] is False
    assert second_result["deployment_authorized"] is False
    with pytest.raises(ValueError, match="cycle_scope"):
        cycle.run_independent_research_cycles(
            registry, (candidate(90),), (first,),
            cycle_scope={"hypothesis_id": "hypothesis-a"},
        )
    registry.close()



def test_durable_cycle_renews_lease_during_slow_candidate_refinement(tmp_path, monkeypatch):
    import time
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    registry = ExperimentRegistry()
    journal = ResearchCycleJournal(tmp_path / "slow-refinement.sqlite3")
    parent = candidate(90)
    child = candidate(120, parent.candidate_id)
    first, second = dataset(1, "refine-holdout-1"), dataset(10, "refine-holdout-2")

    def evaluate(*args, **kwargs):
        return {
            "experiment_ids": [], "evidence_fingerprint": "sha256:" + "4" * 64,
            "ranking": [], "promotion_eligible": False, "deployment_authorized": False,
        }

    def slow_refine(*args, **kwargs):
        time.sleep(1.4)
        return (child,)

    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", evaluate)
    monkeypatch.setattr(cycle, "generate_refined_candidates_from_registered_cohort", slow_refine)
    result = cycle.run_independent_research_cycles(
        registry, (parent,), (first, second), journal=journal,
        worker_id="slow-refinement-worker", lease_seconds=1,
    )

    assert result["rounds_completed"] == 2
    assert journal.get_cycle(result["research_cycle_fingerprint"])["status"] == "completed"
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["production_model_changed"] is False
    registry.close()


def test_durable_cycle_renews_lease_during_slow_checkpoint_write(tmp_path, monkeypatch):
    import time
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    registry = ExperimentRegistry()
    journal = ResearchCycleJournal(tmp_path / "slow-checkpoint.sqlite3")
    first = dataset(1, "checkpoint-holdout")
    original_append = journal.append_round

    def slow_append(*args, **kwargs):
        time.sleep(1.4)
        return original_append(*args, **kwargs)

    monkeypatch.setattr(journal, "append_round", slow_append)
    monkeypatch.setattr(
        cycle, "run_registered_candidate_cohort",
        lambda *args, **kwargs: {
            "experiment_ids": [], "evidence_fingerprint": "sha256:" + "5" * 64,
            "ranking": [], "promotion_eligible": False, "deployment_authorized": False,
        },
    )
    result = cycle.run_independent_research_cycles(
        registry, (candidate(90),), (first,), journal=journal,
        worker_id="slow-checkpoint-worker", lease_seconds=1,
    )

    assert result["rounds_completed"] == 1
    assert journal.get_cycle(result["research_cycle_fingerprint"])["status"] == "completed"
    assert len(journal.list_rounds(result["research_cycle_fingerprint"])) == 1
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    assert result["production_model_changed"] is False
    registry.close()



def test_heartbeat_failure_prevents_round_checkpoint_and_completion(tmp_path, monkeypatch):
    import time
    from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

    registry = ExperimentRegistry()
    journal = ResearchCycleJournal(tmp_path / "heartbeat-failure.sqlite3")
    first = dataset(1, "heartbeat-failure-holdout")

    def fail_renewal(*args, **kwargs):
        raise RuntimeError("simulated lease renewal failure")

    def slow_cohort(*args, **kwargs):
        time.sleep(1.4)
        return {
            "experiment_ids": [], "evidence_fingerprint": "sha256:" + "6" * 64,
            "ranking": [], "promotion_eligible": False, "deployment_authorized": False,
        }

    monkeypatch.setattr(journal, "renew_lease", fail_renewal)
    monkeypatch.setattr(cycle, "run_registered_candidate_cohort", slow_cohort)
    with pytest.raises(RuntimeError, match="research-cycle lease heartbeat failed"):
        cycle.run_independent_research_cycles(
            registry, (candidate(90),), (first,), journal=journal,
            worker_id="heartbeat-failure-worker", lease_seconds=1,
        )

    with journal._connect() as db:
        row = db.execute(
            "SELECT status, lease_owner FROM research_cycles"
        ).fetchone()
    assert row["status"] == "running"
    assert row["lease_owner"] == "heartbeat-failure-worker"
    with journal._connect() as db:
        cycle_id = db.execute(
            "SELECT cycle_id FROM research_cycles"
        ).fetchone()["cycle_id"]
    assert journal.list_rounds(cycle_id) == []
    registry.close()

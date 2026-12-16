from dataclasses import replace
from datetime import datetime, timezone, timedelta

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.evaluation.expected_goals_holdout import (
    _over_2_5_probability,
    evaluate_expected_goals_holdout,
)
from omegaplus_engine.models.governed_expected_goals import (
    GovernedExpectedGoalsInputs,
    fit_governed_expected_goals,
)

FIT = datetime(2025, 8, 1, tzinfo=timezone.utc)
EVAL_END = datetime(2025, 9, 1, tzinfo=timezone.utc)


def record(mid, day, home="A", away="B", hg=2, ag=1):
    kickoff = FIT + timedelta(days=day)
    return MatchRecord(mid, kickoff, "League", home, away, hg, ag, "test",
                       kickoff + timedelta(days=1))


def make_candidate():
    training = tuple([
        record("t1", -20, "A", "B", 2, 1),
        record("t2", -19, "B", "A", 0, 2),
        record("t3", -18, "A", "C", 3, 0),
        record("t4", -17, "C", "B", 1, 2),
        record("t5", -16, "B", "C", 1, 1),
        record("t6", -15, "C", "A", 2, 1),
    ])
    inputs = GovernedExpectedGoalsInputs(
        training_records=training,
        dataset_fingerprint="a" * 64,
        readiness_audit_fingerprint="b" * 64,
        fit_cutoff_utc=FIT,
    )
    return fit_governed_expected_goals(
        inputs, training_authorized=True, minimum_rows=5
    )


def test_poisson_total_probability_is_bounded_and_monotonic():
    low = _over_2_5_probability(0.5, 0.5)
    high = _over_2_5_probability(1.5, 1.5)
    assert 0 <= low <= 1
    assert 0 <= high <= 1
    assert high > low


def test_evaluates_later_holdout_and_returns_proper_metrics():
    candidate = make_candidate()
    holdout = tuple(record(f"h{i}", i, hg=(i % 4), ag=(i % 2)) for i in range(1, 11))
    report = evaluate_expected_goals_holdout(
        candidate, holdout, evaluation_cutoff_utc=EVAL_END, minimum_rows=10
    )
    assert report["market_scope"] == "over_2_5"
    assert report["metrics"]["sample_size"] == 10
    assert 0 <= report["metrics"]["brier_score"] <= 1
    assert report["metrics"]["log_loss"] >= 0
    assert report["promotion_eligible"] is False
    assert report["production_authorized"] is False
    assert report["evidence_fingerprint"].startswith("sha256:")


def test_rejects_training_overlap_duplicate_and_unsorted_holdout():
    candidate = make_candidate()
    with pytest.raises(ValueError, match="overlaps"):
        evaluate_expected_goals_holdout(
            candidate, (record("overlap", -1),),
            evaluation_cutoff_utc=EVAL_END, minimum_rows=1,
        )
    duplicate = (record("dup", 1), record("dup", 2))
    with pytest.raises(ValueError, match="unique"):
        evaluate_expected_goals_holdout(
            candidate, duplicate, evaluation_cutoff_utc=EVAL_END, minimum_rows=1
        )
    unsorted = (record("later", 2), record("earlier", 1))
    with pytest.raises(ValueError, match="chronologically"):
        evaluate_expected_goals_holdout(
            candidate, unsorted, evaluation_cutoff_utc=EVAL_END, minimum_rows=1
        )


def test_rejects_invalid_window_and_insufficient_holdout():
    candidate = make_candidate()
    with pytest.raises(ValueError, match="later than"):
        evaluate_expected_goals_holdout(
            candidate, (record("h1", 1),),
            evaluation_cutoff_utc=FIT, minimum_rows=1,
        )
    with pytest.raises(ValueError, match="at least"):
        evaluate_expected_goals_holdout(
            candidate, (record("h1", 1),),
            evaluation_cutoff_utc=EVAL_END, minimum_rows=2,
        )


def test_rejects_downstream_authorized_candidate():
    candidate = replace(make_candidate(), production_authorized=True)
    with pytest.raises(PermissionError, match="not authorized"):
        evaluate_expected_goals_holdout(
            candidate, (record("h1", 1),),
            evaluation_cutoff_utc=EVAL_END, minimum_rows=1,
        )


def test_candidate_artifact_fingerprint_binds_fitted_model_state():
    candidate = make_candidate()
    original = candidate.artifact_fingerprint
    assert len(original) == 64
    assert candidate.artifact_fingerprint == original
    candidate.model.competition_rates["league"] = (9.0, 9.0)
    assert candidate.artifact_fingerprint != original


def test_preregistered_expected_goals_holdout_binds_plan_artifact_and_dataset(
    tmp_path, monkeypatch
):
    from omegaplus_engine.evaluation import preregistration_ledger as ledger_module
    from omegaplus_engine.evaluation.preregistered_plan import (
        create_preregistered_evaluation_plan,
    )
    from omegaplus_engine.evaluation.preregistration_ledger import PreregistrationLedger
    from omegaplus_engine.evaluation.protected_holdout import (
        ProtectedHoldoutDataset,
        run_preregistered_expected_goals_holdout,
    )

    monkeypatch.setattr(
        ledger_module, "_utc_now",
        lambda: datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    candidate = make_candidate()
    rows = tuple(
        record(f"protected-{i}", 520 + i, hg=i % 4, ag=i % 2)
        for i in range(10)
    )
    dataset_fp = ProtectedHoldoutDataset.compute_fingerprint(rows)
    plan = create_preregistered_evaluation_plan(
        plan_id="eg-protected-holdout-v1",
        registered_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        holdout_start_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        holdout_end_utc=datetime(2027, 2, 1, tzinfo=timezone.utc),
        candidate_ids=("baseline", "eg-candidate"),
        baseline_candidate_id="baseline",
        candidate_artifact_fingerprints={
            "baseline": "a" * 64,
            "eg-candidate": candidate.artifact_fingerprint,
        },
        dataset_fingerprint=dataset_fp,
        primary_metric="log_loss",
        paired_test_method="paired_block_permutation_v1",
        minimum_holdout_rows=10,
    )
    ledger = PreregistrationLedger(tmp_path / "eg-protected.sqlite")
    ledger.register(plan.to_dict())
    loaded = []

    def load():
        loaded.append(True)
        return ProtectedHoldoutDataset(dataset_fp, rows)

    report = run_preregistered_expected_goals_holdout(
        ledger, plan, candidate_id="eg-candidate",
        candidate=candidate, load_holdout=load,
    )
    assert loaded == [True]
    assert report["metrics"]["sample_size"] == 10
    assert report["preregistration_plan_fingerprint"] == plan.plan_fingerprint
    assert report["candidate_artifact_fingerprint"] == candidate.artifact_fingerprint
    assert report["protected_dataset_fingerprint"] == dataset_fp
    assert report["promotion_eligible"] is False
    assert report["production_authorized"] is False


def test_preregistered_expected_goals_rejects_wrong_candidate_before_loading(
    tmp_path, monkeypatch
):
    from omegaplus_engine.evaluation import preregistration_ledger as ledger_module
    from omegaplus_engine.evaluation.preregistered_plan import (
        create_preregistered_evaluation_plan,
    )
    from omegaplus_engine.evaluation.preregistration_ledger import PreregistrationLedger
    from omegaplus_engine.evaluation.protected_holdout import (
        ProtectedHoldoutDataset,
        run_preregistered_expected_goals_holdout,
    )

    monkeypatch.setattr(
        ledger_module, "_utc_now",
        lambda: datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    candidate = make_candidate()
    plan = create_preregistered_evaluation_plan(
        plan_id="eg-wrong-candidate-v1",
        registered_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        holdout_start_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        holdout_end_utc=datetime(2027, 2, 1, tzinfo=timezone.utc),
        candidate_ids=("baseline", "eg-candidate"),
        baseline_candidate_id="baseline",
        candidate_artifact_fingerprints={
            "baseline": "a" * 64,
            "eg-candidate": "b" * 64,
        },
        dataset_fingerprint="c" * 64,
        primary_metric="log_loss",
        paired_test_method="paired_block_permutation_v1",
        minimum_holdout_rows=2,
    )
    ledger = PreregistrationLedger(tmp_path / "eg-wrong-candidate.sqlite")
    ledger.register(plan.to_dict())
    calls = []
    with pytest.raises(ValueError, match="artifact"):
        run_preregistered_expected_goals_holdout(
            ledger, plan, candidate_id="eg-candidate", candidate=candidate,
            load_holdout=lambda: calls.append("load") or ProtectedHoldoutDataset(
                "c" * 64, (record("protected", 520),)
            ),
        )
    assert calls == []


def test_preregistered_expected_goals_rejects_dataset_fingerprint_mismatch(
    tmp_path, monkeypatch
):
    from omegaplus_engine.evaluation import preregistration_ledger as ledger_module
    from omegaplus_engine.evaluation.preregistered_plan import (
        create_preregistered_evaluation_plan,
    )
    from omegaplus_engine.evaluation.preregistration_ledger import PreregistrationLedger
    from omegaplus_engine.evaluation.protected_holdout import (
        ProtectedHoldoutDataset,
        run_preregistered_expected_goals_holdout,
    )

    monkeypatch.setattr(
        ledger_module, "_utc_now",
        lambda: datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    candidate = make_candidate()
    plan = create_preregistered_evaluation_plan(
        plan_id="eg-wrong-dataset-v1",
        registered_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        holdout_start_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        holdout_end_utc=datetime(2027, 2, 1, tzinfo=timezone.utc),
        candidate_ids=("baseline", "eg-candidate"),
        baseline_candidate_id="baseline",
        candidate_artifact_fingerprints={
            "baseline": "a" * 64,
            "eg-candidate": candidate.artifact_fingerprint,
        },
        dataset_fingerprint="c" * 64,
        primary_metric="log_loss",
        paired_test_method="paired_block_permutation_v1",
        minimum_holdout_rows=2,
    )
    ledger = PreregistrationLedger(tmp_path / "eg-wrong-dataset.sqlite")
    ledger.register(plan.to_dict())
    calls = []
    wrong_rows = (record("protected", 520), record("protected-2", 521))
    wrong_dataset_fp = ProtectedHoldoutDataset.compute_fingerprint(wrong_rows)
    with pytest.raises(ValueError, match="dataset fingerprint"):
        run_preregistered_expected_goals_holdout(
            ledger, plan, candidate_id="eg-candidate", candidate=candidate,
            load_holdout=lambda: calls.append("load") or ProtectedHoldoutDataset(
                wrong_dataset_fp, wrong_rows
            ),
        )
    assert calls == ["load"]


def test_preregistered_expected_goals_rejects_rows_outside_frozen_window(
    tmp_path, monkeypatch
):
    from omegaplus_engine.evaluation import preregistration_ledger as ledger_module
    from omegaplus_engine.evaluation.preregistered_plan import (
        create_preregistered_evaluation_plan,
    )
    from omegaplus_engine.evaluation.preregistration_ledger import PreregistrationLedger
    from omegaplus_engine.evaluation.protected_holdout import (
        ProtectedHoldoutDataset,
        run_preregistered_expected_goals_holdout,
    )

    monkeypatch.setattr(
        ledger_module, "_utc_now",
        lambda: datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    candidate = make_candidate()
    rows = (record("too-early", 517), record("in-window", 520))
    dataset_fp = ProtectedHoldoutDataset.compute_fingerprint(rows)
    plan = create_preregistered_evaluation_plan(
        plan_id="eg-window-v1",
        registered_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        holdout_start_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        holdout_end_utc=datetime(2027, 2, 1, tzinfo=timezone.utc),
        candidate_ids=("baseline", "eg-candidate"),
        baseline_candidate_id="baseline",
        candidate_artifact_fingerprints={
            "baseline": "a" * 64,
            "eg-candidate": candidate.artifact_fingerprint,
        },
        dataset_fingerprint=dataset_fp,
        primary_metric="log_loss",
        paired_test_method="paired_block_permutation_v1",
        minimum_holdout_rows=2,
    )
    ledger = PreregistrationLedger(tmp_path / "eg-window.sqlite")
    ledger.register(plan.to_dict())
    with pytest.raises(ValueError, match="outside the preregistered window"):
        run_preregistered_expected_goals_holdout(
            ledger, plan, candidate_id="eg-candidate", candidate=candidate,
            load_holdout=lambda: ProtectedHoldoutDataset(dataset_fp, rows),
        )


def test_preregistered_expected_goals_rechecks_artifact_after_loader_mutation(
    tmp_path, monkeypatch
):
    from omegaplus_engine.evaluation import preregistration_ledger as ledger_module
    from omegaplus_engine.evaluation.preregistered_plan import (
        create_preregistered_evaluation_plan,
    )
    from omegaplus_engine.evaluation.preregistration_ledger import PreregistrationLedger
    from omegaplus_engine.evaluation.protected_holdout import (
        ProtectedHoldoutDataset,
        run_preregistered_expected_goals_holdout,
    )

    monkeypatch.setattr(
        ledger_module, "_utc_now",
        lambda: datetime(2026, 6, 1, tzinfo=timezone.utc),
    )
    candidate = make_candidate()
    rows = (record("protected-1", 520), record("protected-2", 521))
    dataset_fp = ProtectedHoldoutDataset.compute_fingerprint(rows)
    plan = create_preregistered_evaluation_plan(
        plan_id="eg-loader-mutation-v1",
        registered_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        holdout_start_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        holdout_end_utc=datetime(2027, 2, 1, tzinfo=timezone.utc),
        candidate_ids=("baseline", "eg-candidate"),
        baseline_candidate_id="baseline",
        candidate_artifact_fingerprints={
            "baseline": "a" * 64,
            "eg-candidate": candidate.artifact_fingerprint,
        },
        dataset_fingerprint=dataset_fp,
        primary_metric="log_loss",
        paired_test_method="paired_block_permutation_v1",
        minimum_holdout_rows=2,
    )
    ledger = PreregistrationLedger(tmp_path / "eg-loader-mutation.sqlite")
    ledger.register(plan.to_dict())

    def load_and_mutate():
        candidate.model.competition_rates["league"] = (8.0, 8.0)
        return ProtectedHoldoutDataset(dataset_fp, rows)

    with pytest.raises(ValueError, match="changed after preregistration"):
        run_preregistered_expected_goals_holdout(
            ledger, plan, candidate_id="eg-candidate", candidate=candidate,
            load_holdout=load_and_mutate,
        )


def test_candidate_artifact_fingerprint_rejects_inconsistent_fit_metadata():
    candidate = make_candidate()
    inconsistent_cutoff = replace(
        candidate, fit_cutoff_utc=candidate.fit_cutoff_utc + timedelta(days=1)
    )
    with pytest.raises(ValueError, match="cutoffs do not match"):
        _ = inconsistent_cutoff.artifact_fingerprint

    inconsistent_rows = replace(candidate, training_rows=candidate.training_rows + 1)
    with pytest.raises(ValueError, match="row counts do not match"):
        _ = inconsistent_rows.artifact_fingerprint

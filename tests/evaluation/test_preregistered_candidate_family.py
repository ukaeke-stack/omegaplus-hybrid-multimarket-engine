from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.evaluation.preregistered_candidate_family import (
    run_preregistered_expected_goals_candidate_family,
)
from omegaplus_engine.evaluation.preregistered_plan import (
    create_preregistered_evaluation_plan,
)
from omegaplus_engine.evaluation.preregistration_ledger import PreregistrationLedger
from omegaplus_engine.evaluation.protected_holdout import ProtectedHoldoutDataset
from omegaplus_engine.models.governed_expected_goals import (
    GovernedExpectedGoalsInputs,
    fit_governed_expected_goals,
)

UTC = timezone.utc
FIT = datetime(2025, 8, 1, tzinfo=UTC)


def record(match_id, day, home="A", away="B", hg=2, ag=1):
    kickoff = FIT + timedelta(days=day)
    return MatchRecord(
        match_id, kickoff, "League", home, away, hg, ag, "test",
        kickoff + timedelta(days=1),
    )


def candidate(prior_strength):
    training = tuple([
        record("train-1", -20, "A", "B", 2, 1),
        record("train-2", -19, "B", "A", 0, 2),
        record("train-3", -18, "A", "C", 3, 0),
        record("train-4", -17, "C", "B", 1, 2),
        record("train-5", -16, "B", "C", 1, 1),
        record("train-6", -15, "C", "A", 2, 1),
    ])
    return fit_governed_expected_goals(
        GovernedExpectedGoalsInputs(
            training_records=training,
            dataset_fingerprint="a" * 64,
            readiness_audit_fingerprint="b" * 64,
            fit_cutoff_utc=FIT,
        ),
        training_authorized=True,
        minimum_rows=5,
        prior_strength=prior_strength,
    )


def setup_plan(tmp_path, monkeypatch):
    from omegaplus_engine.evaluation import preregistration_ledger as ledger_module

    monkeypatch.setattr(
        ledger_module, "_utc_now",
        lambda: datetime(2026, 6, 1, tzinfo=UTC),
    )
    candidates = {
        "baseline": candidate(8.0),
        "challenger": candidate(12.0),
    }
    rows = tuple(
        record(f"holdout-{i}", 520 + i, hg=i % 4, ag=i % 2)
        for i in range(12)
    )
    dataset_fp = ProtectedHoldoutDataset.compute_fingerprint(rows)
    plan = create_preregistered_evaluation_plan(
        plan_id="candidate-family-test-v1",
        registered_at_utc=datetime(2026, 1, 1, tzinfo=UTC),
        holdout_start_utc=datetime(2027, 1, 1, tzinfo=UTC),
        holdout_end_utc=datetime(2027, 2, 1, tzinfo=UTC),
        candidate_ids=("baseline", "challenger"),
        baseline_candidate_id="baseline",
        candidate_artifact_fingerprints={
            key: value.artifact_fingerprint for key, value in candidates.items()
        },
        dataset_fingerprint=dataset_fp,
        primary_metric="log_loss",
        paired_test_method="paired_block_permutation_v1",
        family_alpha=0.05,
        minimum_holdout_rows=10,
    )
    ledger = PreregistrationLedger(tmp_path / "candidate-family.sqlite")
    ledger.register(plan.to_dict())
    dataset = ProtectedHoldoutDataset(dataset_fp, rows)
    return ledger, plan, candidates, dataset


def test_evaluates_complete_candidate_family_on_same_protected_rows(tmp_path, monkeypatch):
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch)
    calls = []
    report = run_preregistered_expected_goals_candidate_family(
        ledger, plan, candidates=candidates,
        load_holdout=lambda: calls.append("loaded") or dataset,
    )
    assert calls == ["loaded"]
    assert report["family_evaluation_complete"] is True
    assert report["candidate_ids"] == ["baseline", "challenger"]
    assert report["common_holdout_rows"] == 12
    assert len(report["paired_comparisons_vs_baseline"]) == 1
    comparison = report["paired_comparisons_vs_baseline"][0]
    assert comparison["candidate_id"] == "challenger"
    assert comparison["permutation_method"] == "exact_block_sign_flip"
    assert "holm_adjusted_p_value" in comparison
    assert report["champion_selected"] is False
    assert report["forecasting_authorized"] is False
    assert report["production_authorized"] is False


def test_rejects_missing_candidate_before_loading(tmp_path, monkeypatch):
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch)
    calls = []
    with pytest.raises(ValueError, match="exactly every"):
        run_preregistered_expected_goals_candidate_family(
            ledger, plan, candidates={"baseline": candidates["baseline"]},
            load_holdout=lambda: calls.append("loaded") or dataset,
        )
    assert calls == []


def test_rejects_artifact_mismatch_before_loading(tmp_path, monkeypatch):
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch)
    candidates["challenger"] = candidate(20.0)
    calls = []
    with pytest.raises(ValueError, match="artifact does not match"):
        run_preregistered_expected_goals_candidate_family(
            ledger, plan, candidates=candidates,
            load_holdout=lambda: calls.append("loaded") or dataset,
        )
    assert calls == []


def test_rejects_wrong_registered_test_method(tmp_path, monkeypatch):
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch)
    wrong_plan = create_preregistered_evaluation_plan(
        plan_id="unsupported-test-method",
        registered_at_utc=datetime(2026, 1, 1, tzinfo=UTC),
        holdout_start_utc=datetime(2027, 1, 1, tzinfo=UTC),
        holdout_end_utc=datetime(2027, 2, 1, tzinfo=UTC),
        candidate_ids=("baseline", "challenger"),
        baseline_candidate_id="baseline",
        candidate_artifact_fingerprints={
            key: value.artifact_fingerprint for key, value in candidates.items()
        },
        dataset_fingerprint=dataset.dataset_fingerprint,
        primary_metric="log_loss",
        paired_test_method="paired_moving_block_bootstrap_v1",
        minimum_holdout_rows=10,
    )
    with pytest.raises(ValueError, match="unsupported preregistered"):
        run_preregistered_expected_goals_candidate_family(
            ledger, wrong_plan, candidates=candidates,
            load_holdout=lambda: dataset,
        )

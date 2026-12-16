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


def setup_plan(tmp_path, monkeypatch, rows=None):
    from omegaplus_engine.evaluation import preregistration_ledger as ledger_module

    monkeypatch.setattr(
        ledger_module, "_utc_now",
        lambda: datetime(2026, 6, 1, tzinfo=UTC),
    )
    candidates = {
        "baseline": candidate(8.0),
        "challenger": candidate(12.0),
    }
    if rows is None:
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


def test_rejects_dataset_fingerprint_mismatch_after_loading(tmp_path, monkeypatch):
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch)
    wrong_rows = tuple(record(f"wrong-{i}", 520 + i) for i in range(12))
    wrong = ProtectedHoldoutDataset(
        ProtectedHoldoutDataset.compute_fingerprint(wrong_rows), wrong_rows
    )
    with pytest.raises(ValueError, match="fingerprint does not match"):
        run_preregistered_expected_goals_candidate_family(
            ledger, plan, candidates=candidates, load_holdout=lambda: wrong,
        )


def test_rejects_holdout_row_outside_registered_window(tmp_path, monkeypatch):
    rows = (record("early", 517),) + tuple(
        record(f"holdout-{i}", 520 + i, hg=i % 4, ag=i % 2)
        for i in range(1, 12)
    )
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch, rows=rows)
    with pytest.raises(ValueError, match="outside preregistered"):
        run_preregistered_expected_goals_candidate_family(
            ledger, plan, candidates=candidates, load_holdout=lambda: dataset,
        )


def test_rejects_holdout_below_preregistered_minimum(tmp_path, monkeypatch):
    rows = tuple(
        record(f"holdout-{i}", 520 + i, hg=i % 4, ag=i % 2)
        for i in range(8)
    )
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch, rows=rows)
    with pytest.raises(ValueError, match="fewer rows"):
        run_preregistered_expected_goals_candidate_family(
            ledger, plan, candidates=candidates, load_holdout=lambda: dataset,
        )


def test_rechecks_candidate_artifact_after_loader_returns(tmp_path, monkeypatch):
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch)
    replacement = candidate(20.0)

    def load_and_mutate():
        candidates["challenger"] = replacement
        return dataset

    with pytest.raises(ValueError, match="changed after holdout loading"):
        run_preregistered_expected_goals_candidate_family(
            ledger, plan, candidates=candidates, load_holdout=load_and_mutate,
        )


def test_block_sign_flip_monte_carlo_is_deterministic():
    from omegaplus_engine.evaluation.preregistered_candidate_family import (
        _block_permutation_p_value,
    )

    differences = [(-1.0 if i % 3 else 0.5) for i in range(1_000)]
    first = _block_permutation_p_value(differences, seed=12345)
    second = _block_permutation_p_value(differences, seed=12345)
    assert first == second
    assert first["permutation_method"] == "monte_carlo_block_sign_flip"
    assert first["permutation_draws"] == 20_000
    assert first["block_count"] > 16
    assert 0 < first["raw_p_value"] <= 1


def test_holm_adjustment_is_monotonic_in_sorted_p_value_order():
    from omegaplus_engine.evaluation.preregistered_candidate_family import (
        _holm_adjust,
    )

    comparisons = [
        {"raw_p_value": 0.03},
        {"raw_p_value": 0.001},
        {"raw_p_value": 0.02},
    ]
    adjusted = _holm_adjust(comparisons, 0.05)
    by_raw = sorted(adjusted, key=lambda item: item["raw_p_value"])
    values = [item["holm_adjusted_p_value"] for item in by_raw]
    assert values == sorted(values)
    assert by_raw[0]["holm_adjusted_p_value"] == pytest.approx(0.003)
    assert by_raw[1]["holm_adjusted_p_value"] == pytest.approx(0.04)
    assert by_raw[2]["holm_adjusted_p_value"] == pytest.approx(0.04)



def test_candidate_family_uses_chronological_order_not_loader_tuple_order(tmp_path, monkeypatch):
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch)
    chronological = run_preregistered_expected_goals_candidate_family(
        ledger, plan, candidates=candidates, load_holdout=lambda: dataset,
    )
    reversed_rows = tuple(reversed(dataset.records))
    reversed_dataset = ProtectedHoldoutDataset(
        ProtectedHoldoutDataset.compute_fingerprint(reversed_rows), reversed_rows
    )
    reversed_report = run_preregistered_expected_goals_candidate_family(
        ledger, plan, candidates=candidates, load_holdout=lambda: reversed_dataset,
    )
    assert reversed_report["common_holdout_match_ids"] == chronological["common_holdout_match_ids"]
    assert reversed_report["paired_comparisons_vs_baseline"] == chronological["paired_comparisons_vs_baseline"]

def test_rejects_candidate_model_mutation_during_scoring(tmp_path, monkeypatch):
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch)
    from omegaplus_engine.models.governed_expected_goals import (
        GovernedExpectedGoalsCandidate,
    )

    original_predict = GovernedExpectedGoalsCandidate.predict

    def mutating_predict(self, **kwargs):
        if self is candidates["challenger"]:
            self.model.team_home.clear()
        return original_predict(self, **kwargs)

    monkeypatch.setattr(GovernedExpectedGoalsCandidate, "predict", mutating_predict)
    with pytest.raises(ValueError, match="artifact changed during evaluation"):
        run_preregistered_expected_goals_candidate_family(
            ledger, plan, candidates=candidates, load_holdout=lambda: dataset,
        )

def test_rejects_training_authorization_revoked_by_loader(tmp_path, monkeypatch):
    ledger, plan, candidates, dataset = setup_plan(tmp_path, monkeypatch)

    def load_and_revoke():
        object.__setattr__(candidates["challenger"], "training_authorized", False)
        return dataset

    with pytest.raises(PermissionError, match="training authorization changed"):
        run_preregistered_expected_goals_candidate_family(
            ledger, plan, candidates=candidates, load_holdout=load_and_revoke,
        )

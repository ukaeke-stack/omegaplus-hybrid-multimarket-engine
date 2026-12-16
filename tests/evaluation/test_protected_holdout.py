from datetime import datetime, timezone

import pytest

from omegaplus_engine.evaluation.preregistered_plan import create_preregistered_evaluation_plan
from omegaplus_engine.evaluation.preregistration_ledger import LedgerIntegrityError, PreregistrationLedger
from omegaplus_engine.evaluation.protected_holdout import run_preregistered_holdout_evaluation

UTC = timezone.utc


def _plan(plan_id="protected-plan-1", dataset_fingerprint="c" * 64):
    return create_preregistered_evaluation_plan(
        plan_id=plan_id,
        registered_at_utc=datetime(2026, 1, 1, tzinfo=UTC),
        holdout_start_utc=datetime(2027, 1, 1, tzinfo=UTC),
        holdout_end_utc=datetime(2027, 2, 1, tzinfo=UTC),
        candidate_ids=("candidate-a", "candidate-b"),
        baseline_candidate_id="candidate-a",
        candidate_artifact_fingerprints={"candidate-a": "a" * 64, "candidate-b": "b" * 64},
        dataset_fingerprint=dataset_fingerprint,
        primary_metric="log_loss",
        paired_test_method="paired_block_permutation_v1",
    )


def _ledger(tmp_path, monkeypatch):
    from omegaplus_engine.evaluation import preregistration_ledger as ledger_module
    monkeypatch.setattr(
        ledger_module, "_utc_now",
        lambda: datetime(2026, 6, 1, tzinfo=UTC),
    )
    return PreregistrationLedger(tmp_path / "protected.sqlite")


def test_holdout_loader_runs_only_after_exact_ledger_verification(tmp_path, monkeypatch):
    ledger = _ledger(tmp_path, monkeypatch)
    plan = _plan()
    ledger.register(plan.to_dict())
    calls = []
    result = run_preregistered_holdout_evaluation(
        ledger, plan,
        load_holdout=lambda: calls.append("load") or ["holdout-row"],
        evaluate=lambda rows, registered: calls.append("evaluate") or (rows, registered.plan_id),
    )
    assert calls == ["load", "evaluate"]
    assert result == (["holdout-row"], plan.plan_id)


def test_missing_registration_never_calls_holdout_loader(tmp_path, monkeypatch):
    ledger = _ledger(tmp_path, monkeypatch)
    calls = []
    with pytest.raises(LedgerIntegrityError, match="exactly one"):
        run_preregistered_holdout_evaluation(
            ledger, _plan(),
            load_holdout=lambda: calls.append("load"),
            evaluate=lambda rows, registered: rows,
        )
    assert calls == []


def test_mismatched_plan_never_calls_holdout_loader(tmp_path, monkeypatch):
    ledger = _ledger(tmp_path, monkeypatch)
    ledger.register(_plan().to_dict())
    calls = []
    with pytest.raises(LedgerIntegrityError, match="does not exactly match"):
        run_preregistered_holdout_evaluation(
            ledger, _plan(dataset_fingerprint="d" * 64),
            load_holdout=lambda: calls.append("load"),
            evaluate=lambda rows, registered: rows,
        )
    assert calls == []


def test_tampered_ledger_never_calls_holdout_loader(tmp_path, monkeypatch):
    import sqlite3

    path = tmp_path / "protected.sqlite"
    ledger = _ledger(tmp_path, monkeypatch)
    ledger.register(_plan().to_dict())
    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER preregistration_no_update")
        db.execute("UPDATE preregistration_records SET plan_id = 'rewritten'")
    calls = []
    with pytest.raises(LedgerIntegrityError):
        run_preregistered_holdout_evaluation(
            ledger, _plan(),
            load_holdout=lambda: calls.append("load"),
            evaluate=lambda rows, registered: rows,
        )
    assert calls == []



def test_loader_failure_never_invokes_evaluator(tmp_path, monkeypatch):
    ledger = _ledger(tmp_path, monkeypatch)
    plan = _plan()
    ledger.register(plan.to_dict())
    calls = []

    def fail_loading():
        calls.append("load")
        raise OSError("protected dataset unavailable")

    with pytest.raises(OSError, match="protected dataset unavailable"):
        run_preregistered_holdout_evaluation(
            ledger, plan,
            load_holdout=fail_loading,
            evaluate=lambda rows, registered: calls.append("evaluate"),
        )
    assert calls == ["load"]


def test_evaluator_receives_only_rows_returned_after_registration_gate(tmp_path, monkeypatch):
    ledger = _ledger(tmp_path, monkeypatch)
    plan = _plan()
    ledger.register(plan.to_dict())
    protected_rows = object()
    calls = []

    def load():
        calls.append("load")
        return protected_rows

    def evaluate(rows, registered):
        calls.append("evaluate")
        assert rows is protected_rows
        assert registered.plan_fingerprint == plan.plan_fingerprint
        return {"scored": True}

    assert run_preregistered_holdout_evaluation(
        ledger, plan, load_holdout=load, evaluate=evaluate
    ) == {"scored": True}
    assert calls == ["load", "evaluate"]

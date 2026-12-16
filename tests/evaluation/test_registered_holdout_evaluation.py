from datetime import datetime, timedelta, timezone
import pytest
from omegaplus_engine.evaluation import preregistration_ledger as ledger_module
from omegaplus_engine.evaluation.preregistered_plan import create_preregistered_evaluation_plan
from omegaplus_engine.evaluation.preregistration_ledger import LedgerIntegrityError, PreregistrationLedger
from omegaplus_engine.evaluation.registered_holdout_evaluation import evaluate_registered_over25_holdout
UTC = timezone.utc
DATASET_FP = "b" * 64
FEATURE_FP = "a" * 64

def make_plan():
    return create_preregistered_evaluation_plan(plan_id="protected-over25-plan", registered_at_utc=datetime(2024, 12, 1, tzinfo=UTC), holdout_start_utc=datetime(2025, 1, 1, tzinfo=UTC), holdout_end_utc=datetime(2026, 1, 1, tzinfo=UTC), candidate_ids=["baseline", "specialist"], baseline_candidate_id="baseline", candidate_artifact_fingerprints={"baseline": "c" * 64, "specialist": "d" * 64}, dataset_fingerprint=DATASET_FP, primary_metric="log_loss", paired_test_method="paired_moving_block_bootstrap", minimum_holdout_rows=100)

def make_rows():
    start = datetime(2025, 1, 1, tzinfo=UTC)
    return [{"match_id": f"fixture-{i}", "kickoff_utc": start + timedelta(days=i), "label": i % 2, "feature_evidence_fingerprint": FEATURE_FP, "probabilities": {"baseline": 0.65 if i % 2 else 0.35, "specialist": 0.60 if i % 2 else 0.40}} for i in range(100)]

def prepare_ledger(tmp_path, monkeypatch, register=True):
    monkeypatch.setattr(ledger_module, "_utc_now", lambda: datetime(2024, 12, 15, tzinfo=UTC))
    ledger = PreregistrationLedger(tmp_path / "registered.sqlite")
    plan = make_plan()
    if register:
        ledger.register(plan.to_dict())
    return plan, ledger

def call_options(ledger, loader):
    return {"ledger": ledger, "holdout_loader": loader, "fit_cutoffs_utc": {"baseline": datetime(2024, 12, 1, tzinfo=UTC), "specialist": datetime(2024, 12, 15, tzinfo=UTC)}, "now_utc": datetime(2026, 1, 2, tzinfo=UTC), "evaluator_options": {"bootstrap_resamples": 200}}

def test_registered_plan_is_verified_before_loader_and_comparison_runs(tmp_path, monkeypatch):
    plan, ledger = prepare_ledger(tmp_path, monkeypatch)
    calls = []
    def loader(received):
        calls.append(received["plan_id"])
        return {"dataset_fingerprint": DATASET_FP, "rows": make_rows()}
    result = evaluate_registered_over25_holdout(plan.to_dict(), **call_options(ledger, loader))
    assert calls == ["protected-over25-plan"]
    assert result["status"] == "registered_holdout_evaluated"
    assert result["evaluation"]["candidate_results"][0]["metrics"]["sample_size"] == 100
    assert result["champion_selected"] is False
    assert result["production_authorized"] is False
    ledger.close()

def test_unregistered_plan_never_calls_loader(tmp_path, monkeypatch):
    plan, ledger = prepare_ledger(tmp_path, monkeypatch, register=False)
    calls = []
    with pytest.raises(LedgerIntegrityError, match="exactly one"):
        evaluate_registered_over25_holdout(plan.to_dict(), **call_options(ledger, lambda _: calls.append(True)))
    assert calls == []
    ledger.close()

def test_holdout_window_must_end_before_loader_runs(tmp_path, monkeypatch):
    plan, ledger = prepare_ledger(tmp_path, monkeypatch)
    calls = []
    options = call_options(ledger, lambda _: calls.append(True))
    options["now_utc"] = datetime(2025, 12, 31, tzinfo=UTC)
    with pytest.raises(LedgerIntegrityError, match="has not ended"):
        evaluate_registered_over25_holdout(plan.to_dict(), **options)
    assert calls == []
    ledger.close()

def test_dataset_fingerprint_mismatch_is_rejected(tmp_path, monkeypatch):
    plan, ledger = prepare_ledger(tmp_path, monkeypatch)
    loader = lambda _: {"dataset_fingerprint": "e" * 64, "rows": make_rows()}
    with pytest.raises(LedgerIntegrityError, match="does not match"):
        evaluate_registered_over25_holdout(plan.to_dict(), **call_options(ledger, loader))
    ledger.close()

def test_modified_plan_is_rejected_before_loader(tmp_path, monkeypatch):
    plan, ledger = prepare_ledger(tmp_path, monkeypatch)
    altered = plan.to_dict()
    altered["primary_metric"] = "brier_score"
    calls = []
    with pytest.raises(LedgerIntegrityError, match="does not exactly match"):
        evaluate_registered_over25_holdout(altered, **call_options(ledger, lambda _: calls.append(True)))
    assert calls == []
    ledger.close()

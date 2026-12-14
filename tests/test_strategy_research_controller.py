from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from omegaplus_engine.strategy.shadow import ShadowForecastLedger
from omegaplus_engine.strategy.research_controller import run_settled_evidence_screening_cycle

UTC = timezone.utc
AS_OF = datetime(2026, 12, 1, tzinfo=UTC)


def make_ledger(monkeypatch, *, samples=120, brier=0.04, log_loss=0.05, ece=0.15, last=None):
    ledger = ShadowForecastLedger()
    evidence = SimpleNamespace(
        settled_count=samples,
        last_settled_at_utc=last or datetime(2026, 11, 30, tzinfo=UTC),
        expected_calibration_error=ece,
        benchmark_id="baseline-v1",
    )
    def build(market_id, candidate_id):
        return {
            "evidence": evidence,
            "brier_score_delta": brier,
            "log_loss_delta": log_loss,
            "forecast_dataset_fingerprint": "sha256:" + "a" * 64,
            "evidence_fingerprint": "sha256:" + "b" * 64,
        }
    monkeypatch.setattr(ledger, "build_evidence", build)
    return ledger


def test_screening_emits_triage_signal_only_and_is_deterministic(monkeypatch):
    ledger = make_ledger(monkeypatch)
    first = run_settled_evidence_screening_cycle(
        ledger, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    second = run_settled_evidence_screening_cycle(
        ledger, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    assert first["cycle_id"] == second["cycle_id"]
    assert first["assessments"][0]["status"] == "research_signal"
    assert first["candidate_generation_performed"] is False
    assert first["promotion_eligible"] is False
    assert first["deployment_authorized"] is False
    ledger.close()


def test_screening_refuses_to_signal_below_sample_floor(monkeypatch):
    ledger = make_ledger(monkeypatch, samples=99)
    result = run_settled_evidence_screening_cycle(
        ledger, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    assert result["assessments"][0]["status"] == "insufficient_evidence"
    assert "brier_score_delta" not in result["assessments"][0]
    ledger.close()


def test_screening_requires_all_degradation_dimensions(monkeypatch):
    ledger = make_ledger(monkeypatch, log_loss=0.001)
    result = run_settled_evidence_screening_cycle(
        ledger, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    assert result["assessments"][0]["status"] == "no_signal"
    ledger.close()


def test_screening_rejects_evidence_after_as_of_boundary(monkeypatch):
    ledger = make_ledger(
        monkeypatch, last=datetime(2026, 12, 2, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="as-of boundary"):
        run_settled_evidence_screening_cycle(
            ledger, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
        )
    ledger.close()


def test_screening_rejects_duplicate_candidates_and_naive_time(monkeypatch):
    ledger = make_ledger(monkeypatch)
    with pytest.raises(ValueError, match="unique"):
        run_settled_evidence_screening_cycle(
            ledger, "over_2_5", ["candidate-a", "candidate-a"], as_of_utc=AS_OF,
        )
    with pytest.raises(ValueError, match="timezone-aware"):
        run_settled_evidence_screening_cycle(
            ledger, "over_2_5", ["candidate-a"], as_of_utc=datetime(2026, 12, 1),
        )
    ledger.close()

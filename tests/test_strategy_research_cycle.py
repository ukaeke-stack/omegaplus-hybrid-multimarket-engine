from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.research_cycle import run_and_persist_research_cycle
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
AS_OF = datetime(2026, 12, 1, tzinfo=UTC)


def make_ledger(monkeypatch, *, brier=0.04, log_loss=0.05, ece=0.15):
    ledger = ShadowForecastLedger()
    evidence = SimpleNamespace(
        settled_count=120,
        last_settled_at_utc=datetime(2026, 11, 30, tzinfo=UTC),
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


def test_cycle_persists_once_and_recovers_after_registry_restart(tmp_path, monkeypatch):
    ledger = make_ledger(monkeypatch)
    database = tmp_path / "research.sqlite"
    first_registry = ResearchHypothesisRegistry(database)
    first = run_and_persist_research_cycle(
        ledger, first_registry, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    assert first["new_hypothesis_count"] == 1
    assert first["existing_hypothesis_count"] == 0
    assert first["persisted_hypotheses"][0]["inserted"] is True
    hypothesis_id = first["persisted_hypotheses"][0]["hypothesis_id"]
    first_registry.close()

    second_registry = ResearchHypothesisRegistry(database)
    second = run_and_persist_research_cycle(
        ledger, second_registry, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    assert second["new_hypothesis_count"] == 0
    assert second["existing_hypothesis_count"] == 1
    assert second["persisted_hypotheses"][0]["hypothesis_id"] == hypothesis_id
    assert second_registry.get(hypothesis_id)["current_status"] == "awaiting_research_review"
    second_registry.close()
    ledger.close()


def test_replayed_cycle_does_not_overwrite_human_review(tmp_path, monkeypatch):
    ledger = make_ledger(monkeypatch)
    registry = ResearchHypothesisRegistry(tmp_path / "research.sqlite")
    result = run_and_persist_research_cycle(
        ledger, registry, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    hypothesis_id = result["persisted_hypotheses"][0]["hypothesis_id"]
    registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer",
        note="Protocol independently checked.",
        occurred_at_utc=datetime.now(UTC) + timedelta(days=1),
    )
    replay = run_and_persist_research_cycle(
        ledger, registry, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    assert replay["existing_hypothesis_count"] == 1
    assert registry.get(hypothesis_id)["current_status"] == "approved_for_validation"
    assert replay["prospective_validation_started"] is False
    assert replay["promotion_eligible"] is False
    registry.close()
    ledger.close()


def test_cycle_with_no_signal_persists_nothing(tmp_path, monkeypatch):
    ledger = make_ledger(monkeypatch, log_loss=0.001)
    registry = ResearchHypothesisRegistry(tmp_path / "research.sqlite")
    result = run_and_persist_research_cycle(
        ledger, registry, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    assert result["persisted_hypotheses"] == []
    assert result["new_hypothesis_count"] == 0
    assert registry.list_hypotheses() == []
    registry.close()
    ledger.close()


def test_cycle_rejects_wrong_registry_type(monkeypatch):
    ledger = make_ledger(monkeypatch)
    import pytest
    with pytest.raises(ValueError, match="ResearchHypothesisRegistry"):
        run_and_persist_research_cycle(
            ledger, object(), "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
        )
    ledger.close()

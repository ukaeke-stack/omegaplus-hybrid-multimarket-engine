from datetime import datetime, timezone
import copy

import pytest

from omegaplus_engine.strategy.research_controller import run_settled_evidence_screening_cycle
from omegaplus_engine.strategy.hypothesis_queue import build_research_hypothesis_queue
from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
AS_OF = datetime(2026, 12, 1, tzinfo=UTC)


def make_proposal(monkeypatch):
    ledger = ShadowForecastLedger()
    from types import SimpleNamespace
    evidence = SimpleNamespace(
        settled_count=120,
        last_settled_at_utc=datetime(2026, 11, 30, tzinfo=UTC),
        expected_calibration_error=0.15,
        benchmark_id="baseline-v1",
    )
    def build(market_id, candidate_id):
        return {
            "evidence": evidence,
            "brier_score_delta": 0.04,
            "log_loss_delta": 0.05,
            "forecast_dataset_fingerprint": "sha256:" + "a" * 64,
            "evidence_fingerprint": "sha256:" + "b" * 64,
        }
    monkeypatch.setattr(ledger, "build_evidence", build)
    cycle = run_settled_evidence_screening_cycle(
        ledger, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    ledger.close()
    return build_research_hypothesis_queue([cycle])["proposals"][0]


def test_registry_persists_proposal_across_reopen_and_is_idempotent(tmp_path, monkeypatch):
    proposal = make_proposal(monkeypatch)
    database = tmp_path / "hypotheses.sqlite"
    first = ResearchHypothesisRegistry(database)
    first_id = first.enqueue(proposal, created_at_utc=AS_OF)
    assert first.enqueue(proposal, created_at_utc=AS_OF) == first_id
    first.close()

    second = ResearchHypothesisRegistry(database)
    record = second.get(first_id)
    assert record["proposal"] == proposal
    assert record["current_status"] == "awaiting_research_review"
    assert len(record["events"]) == 1
    second.close()


def test_registry_records_human_review_as_append_only_event(tmp_path, monkeypatch):
    proposal = make_proposal(monkeypatch)
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(proposal, created_at_utc=AS_OF)
    event_id = registry.record_review(
        hypothesis_id, "approved_for_validation", actor="researcher",
        note="Independent holdout protocol reviewed.",
        occurred_at_utc=datetime(2026, 12, 2, tzinfo=UTC),
    )
    record = registry.get(hypothesis_id)
    assert record["current_status"] == "approved_for_validation"
    assert record["events"][-1]["event_id"] == event_id
    assert record["events"][-1]["actor"] == "researcher"
    assert registry.list_hypotheses(status="approved_for_validation") == [record]
    with pytest.raises(ValueError, match="only hypotheses awaiting review"):
        registry.record_review(
            hypothesis_id, "rejected", actor="researcher", note="Second decision",
            occurred_at_utc=datetime(2026, 12, 3, tzinfo=UTC),
        )
    registry.close()


def test_registry_rejects_system_review_and_nonmonotonic_timestamp(tmp_path, monkeypatch):
    proposal = make_proposal(monkeypatch)
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(proposal, created_at_utc=AS_OF)
    with pytest.raises(ValueError, match="human actor"):
        registry.record_review(hypothesis_id, "rejected", actor="system", note="No")
    with pytest.raises(ValueError, match="non-decreasing"):
        registry.record_review(
            hypothesis_id, "rejected", actor="reviewer", note="Rejected",
            occurred_at_utc=datetime(2026, 11, 30, tzinfo=UTC),
        )
    registry.close()


def test_registry_rejects_forged_identity_and_side_effect_flags(tmp_path, monkeypatch):
    proposal = make_proposal(monkeypatch)
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    forged = copy.deepcopy(proposal)
    forged["candidate_id"] = "other-candidate"
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        registry.enqueue(forged)
    unsafe = copy.deepcopy(proposal)
    unsafe["deployment_authorized"] = True
    with pytest.raises(ValueError, match="authorization"):
        registry.enqueue(unsafe)
    registry.close()


def test_registry_database_prevents_updates_and_deletes(tmp_path, monkeypatch):
    import sqlite3
    proposal = make_proposal(monkeypatch)
    database = tmp_path / "hypotheses.sqlite"
    registry = ResearchHypothesisRegistry(database)
    hypothesis_id = registry.enqueue(proposal, created_at_utc=AS_OF)
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        registry._connection.execute(
            "UPDATE research_hypotheses SET proposal_json = '{}' WHERE hypothesis_id = ?",
            (hypothesis_id,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute(
            "DELETE FROM research_hypothesis_events WHERE hypothesis_id = ?",
            (hypothesis_id,),
        )
    registry.close()

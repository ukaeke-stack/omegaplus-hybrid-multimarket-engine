from datetime import datetime, timezone
from types import SimpleNamespace
from types import SimpleNamespace
import copy
import hashlib
import json

import pytest

from omegaplus_engine.strategy.shadow import ShadowForecastLedger
from omegaplus_engine.strategy.research_controller import run_settled_evidence_screening_cycle
from omegaplus_engine.strategy.hypothesis_queue import build_research_hypothesis_queue

AS_OF = datetime(2026, 12, 1, tzinfo=timezone.utc)


def make_ledger(monkeypatch):
    ledger = ShadowForecastLedger()
    evidence = SimpleNamespace(
        settled_count=120,
        last_settled_at_utc=datetime(2026, 11, 30, tzinfo=timezone.utc),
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
    return ledger


def make_signal_cycle(monkeypatch):
    ledger = make_ledger(monkeypatch)
    cycle = run_settled_evidence_screening_cycle(
        ledger, "over_2_5", ["candidate-a"], as_of_utc=AS_OF,
    )
    ledger.close()
    return cycle


def test_queue_creates_review_only_hypothesis_and_is_deterministic(monkeypatch):
    cycle = make_signal_cycle(monkeypatch)
    first = build_research_hypothesis_queue([cycle])
    second = build_research_hypothesis_queue([cycle])
    assert first["queue_id"] == second["queue_id"]
    assert len(first["proposals"]) == 1
    proposal = first["proposals"][0]
    assert proposal["status"] == "awaiting_research_review"
    assert proposal["required_next_step"] == "independent_hypothesis_review_and_prospective_validation"
    assert proposal["candidate_modified"] is False
    assert proposal["experiment_created"] is False
    assert proposal["promotion_eligible"] is False
    assert proposal["deployment_authorized"] is False


def test_queue_deduplicates_against_existing_and_within_input(monkeypatch):
    cycle = make_signal_cycle(monkeypatch)
    proposal = build_research_hypothesis_queue([cycle])["proposals"][0]
    result = build_research_hypothesis_queue(
        [cycle, cycle],
        previously_queued_fingerprints=[proposal["hypothesis_fingerprint"]],
    )
    assert result["proposals"] == []


def test_queue_ignores_no_signal_and_insufficient_assessments(monkeypatch):
    cycle = make_signal_cycle(monkeypatch)
    cycle["assessments"][0]["status"] = "no_signal"
    payload = {key: value for key, value in cycle.items() if key != "cycle_id"}
    cycle["cycle_id"] = "screening_" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()[:24]
    assert build_research_hypothesis_queue([cycle])["proposals"] == []


def test_queue_rejects_tampered_cycle_and_unsafe_flags(monkeypatch):
    cycle = make_signal_cycle(monkeypatch)
    tampered = copy.deepcopy(cycle)
    tampered["assessments"][0]["settled_samples"] += 1
    with pytest.raises(ValueError, match="integrity"):
        build_research_hypothesis_queue([tampered])
    unsafe = copy.deepcopy(cycle)
    unsafe["deployment_authorized"] = True
    payload = {key: value for key, value in unsafe.items() if key != "cycle_id"}
    unsafe["cycle_id"] = "screening_" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()[:24]
    with pytest.raises(ValueError, match="authorization"):
        build_research_hypothesis_queue([unsafe])


def test_queue_rejects_signal_below_declared_sample_floor(monkeypatch):
    cycle = make_signal_cycle(monkeypatch)
    cycle["assessments"][0]["settled_samples"] = 2
    payload = {key: value for key, value in cycle.items() if key != "cycle_id"}
    cycle["cycle_id"] = "screening_" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()[:24]
    with pytest.raises(ValueError, match="sample floor"):
        build_research_hypothesis_queue([cycle])

from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.evidence_ledger import (
    AdjudicationDecision, EvidenceLedger, EvidenceRecord,
)
from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.validation.shadow_ledger import Over25ShadowLedger
from omegaplus_engine.validation.shadow_operations import ShadowOperationsJournal
from omegaplus_engine.validation.result_adjudication import settle_from_adjudicated_evidence

UTC = timezone.utc
KICKOFF = datetime(2026, 12, 17, 18, 0, tzinfo=UTC)
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
MODEL, DATASET = "a" * 64, "b" * 64


def seed_shadow():
    shadow = Over25ShadowLedger()
    forecast = shadow.record_forecast(
        fixture_id="fixture-1", competition_id="league-1",
        kickoff_utc=KICKOFF, issued_at_utc=KICKOFF - timedelta(hours=1),
        over25_probability=0.7, model_sha256=MODEL, dataset_sha256=DATASET,
    )
    return shadow, forecast


def evidence(ledger, evidence_id, publisher, authority, url, score=(2, 1)):
    ledger.add_evidence(EvidenceRecord(
        evidence_id=evidence_id, discrepancy_id="fixture-1", source_id=evidence_id,
        publisher=publisher, authority_class=authority, url=url,
        observed_at_utc=NOW.isoformat(), claim=f"Final score {score[0]}-{score[1]}",
        home_goals=score[0], away_goals=score[1],
    ))


def decision(ledger, status="confirmed_score", score=(2, 1)):
    ledger.record_decision(AdjudicationDecision(
        decision_id=f"decision-{status}", discrepancy_id="fixture-1", status=status,
        reviewer_id="reviewer-1", rationale="Compared official and independent evidence",
        evidence_ids=("official", "independent"), decided_at_utc=NOW.isoformat(),
        confirmed_home_goals=score[0] if status == "confirmed_score" else None,
        confirmed_away_goals=score[1] if status == "confirmed_score" else None,
    ))


def setup(tmp_path):
    shadow, forecast = seed_shadow()
    evidence_ledger = EvidenceLedger(tmp_path / "evidence.jsonl")
    evidence(evidence_ledger, "official", "League Official", "primary_official",
             "https://league.example/match/1")
    evidence(evidence_ledger, "independent", "Sports Desk", "reputable_media",
             "https://media.example/match/1")
    journal = ShadowOperationsJournal()
    return shadow, forecast, evidence_ledger, journal


def test_confirmed_independent_official_score_settles_over25(tmp_path):
    shadow, forecast, evidence_ledger, journal = setup(tmp_path)
    decision(evidence_ledger)
    settlement = settle_from_adjudicated_evidence(
        shadow, evidence_ledger, journal, forecast_id=forecast,
        discrepancy_id="fixture-1", settled_at_utc=NOW, run_id="run-1",
    )
    assert settlement.startswith("settlement_")
    assert shadow.summary()["settled_fixtures"] == 1
    assert shadow.summary()["brier_score"] == pytest.approx(0.09)
    assert journal.counts()["success"] == 1


def test_latest_unresolved_decision_keeps_result_pending(tmp_path):
    shadow, forecast, evidence_ledger, journal = setup(tmp_path)
    decision(evidence_ledger)
    evidence_ledger.record_decision(AdjudicationDecision(
        decision_id="later-unresolved", discrepancy_id="fixture-1", status="unresolved",
        reviewer_id="reviewer-2", rationale="Conflicting evidence needs review",
        evidence_ids=("official", "independent"), decided_at_utc=NOW.isoformat(),
    ))
    with pytest.raises(ValueError, match="latest adjudication"):
        settle_from_adjudicated_evidence(
            shadow, evidence_ledger, journal, forecast_id=forecast,
            discrepancy_id="fixture-1", settled_at_utc=NOW, run_id="run-2",
        )
    assert shadow.summary()["pending_fixtures"] == 1


def test_missing_adjudication_does_not_settle(tmp_path):
    shadow, forecast, evidence_ledger, journal = setup(tmp_path)
    with pytest.raises(ValueError, match="no adjudication"):
        settle_from_adjudicated_evidence(
            shadow, evidence_ledger, journal, forecast_id=forecast,
            discrepancy_id="fixture-1", settled_at_utc=NOW, run_id="run-3",
        )
    assert shadow.summary()["pending_fixtures"] == 1


def test_single_publisher_cannot_be_adjudicated_as_confirmed(tmp_path):
    shadow, forecast, evidence_ledger, journal = setup(tmp_path)
    # Same publisher identity is rejected by the underlying adjudication ledger.
    evidence_ledger.add_evidence(EvidenceRecord(
        evidence_id="independent2", discrepancy_id="fixture-1", source_id="third",
        publisher="League Official", authority_class="reputable_media",
        url="https://other.example/match/1", observed_at_utc=NOW.isoformat(),
        claim="Same publisher identity", home_goals=2, away_goals=1,
    ))
    with pytest.raises(ValueError, match="two independent publishers"):
        evidence_ledger.record_decision(AdjudicationDecision(
            decision_id="bad", discrepancy_id="fixture-1", status="confirmed_score",
            reviewer_id="reviewer", rationale="Insufficient independence",
            evidence_ids=("official", "independent2"), decided_at_utc=NOW.isoformat(),
            confirmed_home_goals=2, confirmed_away_goals=1,
        ))
    assert shadow.summary()["pending_fixtures"] == 1

    
def test_adjudication_cannot_settle_a_different_fixture(tmp_path):
    shadow, forecast, evidence_ledger, journal = setup(tmp_path)
    decision(evidence_ledger)
    with pytest.raises(ValueError, match="does not match"):
        settle_from_adjudicated_evidence(
            shadow, evidence_ledger, journal, forecast_id=forecast,
            discrepancy_id="another-fixture", settled_at_utc=NOW, run_id="run-4",
        )
    assert shadow.summary()["pending_fixtures"] == 1

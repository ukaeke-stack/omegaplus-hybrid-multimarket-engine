from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger
from omegaplus_engine.reporting.result_settlement import VerifiedResultSettlementService


UTC = timezone.utc
KICKOFF = datetime(2026, 12, 1, 15, 0, tzinfo=UTC)


def record(source, *, home_goals=2, away_goals=1, match_id="fixture-1",
           home="Home FC", away="Away FC", result_state="full_time"):
    return MatchRecord(
        match_id=match_id,
        kickoff_utc=KICKOFF,
        competition="Premier Division",
        home_team=home,
        away_team=away,
        home_goals=home_goals,
        away_goals=away_goals,
        source=source,
        retrieved_at_utc=KICKOFF + timedelta(hours=6),
        result_state=result_state,
    )


def published_ledger():
    ledger = PredictionPerformanceLedger()
    ledger.publish_report(
        report_id="report-2026-12-01",
        report_date_wat="2026-12-01",
        report_type="omegaplus_over25",
        published_at_utc=datetime(2026, 12, 1, 12, 0, tzinfo=UTC),
        selections=[{
            "selection_id": "selection-1",
            "match_id": "fixture-1",
            "competition": "Premier Division",
            "home_team": "Home FC",
            "away_team": "Away FC",
            "kickoff_utc": KICKOFF,
            "market": "over_2_5",
            "selection": "Over 2.5 goals",
            "confidence_pct": 72.5,
            "source_refs": ["fixture-source"],
        }],
    )
    return ledger


def service(ledger):
    policy = ResultSourceTrustPolicy(
        frozenset({"provider-a", "provider-b", "provider-c"})
    )
    return VerifiedResultSettlementService(ledger, policy)


def test_verified_consensus_is_ingested_and_settlement_is_idempotent():
    ledger = published_ledger()
    worker = service(ledger)
    evidence = [record("provider-a"), record("provider-b")]
    settled_at = datetime(2026, 12, 1, 17, 0, tzinfo=UTC)

    first = worker.settle_selection("selection-1", evidence, settled_at_utc=settled_at)
    retry = worker.settle_selection("selection-1", evidence, settled_at_utc=settled_at)

    assert first["status"] == "settlement_appended"
    assert retry["status"] == "existing_settlement_reused"
    history = ledger.report_history("report-2026-12-01")
    events = history["selections"][0]["settlement_events"]
    assert len(events) == 1
    assert events[0]["status"] == "win"
    assert (events[0]["home_goals"], events[0]["away_goals"]) == (2, 1)
    assert ledger.performance(report_date_wat="2026-12-01")["accuracy_pct"] == 100.0


def test_service_rejects_untrusted_or_disagreeing_sources_without_settlement():
    ledger = published_ledger()
    worker = service(ledger)
    settled_at = datetime(2026, 12, 1, 17, 0, tzinfo=UTC)

    with pytest.raises(ValueError, match="untrusted result source"):
        worker.settle_selection(
            "selection-1", [record("provider-a"), record("unknown")],
            settled_at_utc=settled_at,
        )
    with pytest.raises(ValueError, match="full-time score"):
        worker.settle_selection(
            "selection-1",
            [record("provider-a"), record("provider-b", home_goals=1, away_goals=1)],
            settled_at_utc=settled_at,
        )
    assert ledger.performance(report_date_wat="2026-12-01")["pending"] == 1


def test_service_rejects_fixture_identity_mismatch():
    ledger = published_ledger()
    worker = service(ledger)
    with pytest.raises(ValueError, match="does not match the published fixture identity"):
        worker.settle_selection(
            "selection-1",
            [
                record("provider-a", home="Different FC"),
                record("provider-b", home="Different FC"),
            ],
            settled_at_utc=datetime(2026, 12, 1, 17, 0, tzinfo=UTC),
        )
    assert ledger.performance(report_date_wat="2026-12-01")["pending"] == 1

def test_service_rejects_non_final_result_state_before_settlement():
    ledger = published_ledger()
    worker = service(ledger)
    with pytest.raises(ValueError, match="explicitly declare a final result state"):
        worker.settle_selection(
            "selection-1",
            [
                record("provider-a", result_state="in_play"),
                record("provider-b", result_state="in_play"),
            ],
            settled_at_utc=datetime(2026, 12, 1, 17, 0, tzinfo=UTC),
        )
    assert ledger.performance(report_date_wat="2026-12-01")["pending"] == 1



def test_batch_settlement_continues_after_bad_fixture_and_is_idempotent():
    ledger = published_ledger()
    worker = service(ledger)
    settled_at = datetime(2026, 12, 1, 17, 0, tzinfo=UTC)
    batches = [
        ("selection-1", [record("provider-a"), record("provider-b")]),
        ("missing-selection", [record("provider-a"), record("provider-b")]),
    ]

    first = worker.settle_batch(batches, settled_at_utc=settled_at)
    retry = worker.settle_batch(batches, settled_at_utc=settled_at)

    assert first["attempted"] == 2
    assert first["settled_or_reused"] == 1
    assert first["rejected"] == 1
    assert first["outcomes"][0]["status"] == "settlement_appended"
    assert first["outcomes"][1]["status"] == "rejected"
    assert retry["outcomes"][0]["status"] == "existing_settlement_reused"
    assert ledger.performance(report_date_wat="2026-12-01")["win"] == 1


def test_batch_rejects_duplicate_ids_before_any_settlement():
    ledger = published_ledger()
    worker = service(ledger)
    settled_at = datetime(2026, 12, 1, 17, 0, tzinfo=UTC)
    batches = [
        ("selection-1", [record("provider-a"), record("provider-b")]),
        ("selection-1", [record("provider-a"), record("provider-b")]),
    ]
    with pytest.raises(ValueError, match="duplicate selection_id"):
        worker.settle_batch(batches, settled_at_utc=settled_at)
    assert ledger.performance(report_date_wat="2026-12-01")["pending"] == 1

from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.shadow import ShadowForecastLedger


UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
DATASET_FP = "sha256:" + "b" * 64


def _candidate(half_life: int) -> StrategyCandidate:
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:shadow-persistence-test",
        hypothesis=f"Persistence test candidate {half_life}.",
    )


def _record(ledger: ShadowForecastLedger, candidate: StrategyCandidate, benchmark: StrategyCandidate) -> None:
    kickoff = NOW + timedelta(days=1)
    ledger.record_paired_forecast(
        candidate,
        benchmark,
        match_id="persistent-fixture",
        competition="Persistence League",
        home_team="Home",
        away_team="Away",
        kickoff_utc=kickoff,
        forecast_at_utc=kickoff - timedelta(hours=2),
        candidate_frozen_at_utc=NOW,
        research_dataset_fingerprint=DATASET_FP,
        candidate_probability=0.72,
        benchmark_probability=0.61,
    )


def test_file_backed_shadow_ledger_survives_close_and_reopen(tmp_path):
    database = tmp_path / "shadow-ledger.sqlite3"
    candidate = _candidate(90)
    benchmark = _candidate(180)

    first = ShadowForecastLedger(database)
    _record(first, candidate, benchmark)
    forecast_before_restart = first.list_forecasts("over_2_5", candidate.candidate_id)
    assert len(forecast_before_restart) == 1
    first.close()

    reopened = ShadowForecastLedger(database)
    assert reopened.list_forecasts("over_2_5", candidate.candidate_id) == forecast_before_restart

    kickoff = NOW + timedelta(days=1)
    settlement = reopened.settle_fixture(
        "over_2_5",
        candidate.candidate_id,
        "persistent-fixture",
        outcome=True,
        source_provenance="independent-results:test",
        settled_at_utc=kickoff + timedelta(hours=3),
        retrieved_at_utc=kickoff + timedelta(hours=3, minutes=5),
    )
    assert settlement["status"] == "settlement_recorded"
    reopened.close()

    after_restart = ShadowForecastLedger(database)
    evidence = after_restart.build_evidence(
        "over_2_5", candidate.candidate_id, benchmark_id=benchmark.candidate_id
    )
    assert evidence["evidence"].settled_count == 1
    assert evidence["settled_fixture_ids"] == ("persistent-fixture",)
    replay = after_restart.settle_fixture(
        "over_2_5",
        candidate.candidate_id,
        "persistent-fixture",
        outcome=True,
        source_provenance="independent-results:test",
        settled_at_utc=kickoff + timedelta(hours=3),
        retrieved_at_utc=kickoff + timedelta(hours=3, minutes=5),
    )
    assert replay["status"] == "existing_settlement_reused"
    after_restart.close()


def test_file_backed_ledger_reapplies_immutability_guards_after_reopen(tmp_path):
    database = tmp_path / "immutable-shadow-ledger.sqlite3"
    candidate = _candidate(90)
    benchmark = _candidate(180)

    ledger = ShadowForecastLedger(database)
    _record(ledger, candidate, benchmark)
    ledger.close()

    reopened = ShadowForecastLedger(database)
    with pytest.raises(sqlite3.IntegrityError, match="shadow forecasts are immutable"):
        reopened._connection.execute(
            "UPDATE shadow_forecasts SET candidate_probability = 0.1"
        )
    with pytest.raises(sqlite3.IntegrityError, match="shadow forecasts are immutable"):
        reopened._connection.execute("DELETE FROM shadow_forecasts")
    reopened.close()



def test_settlement_rows_are_immutable_after_persistence(tmp_path):
    database = tmp_path / "immutable-settlements.sqlite3"
    candidate = _candidate(90)
    benchmark = _candidate(180)
    ledger = ShadowForecastLedger(database)
    _record(ledger, candidate, benchmark)
    kickoff = NOW + timedelta(days=1)
    ledger.settle_fixture(
        "over_2_5",
        candidate.candidate_id,
        "persistent-fixture",
        outcome=True,
        source_provenance="independent-results:test",
        settled_at_utc=kickoff + timedelta(hours=3),
        retrieved_at_utc=kickoff + timedelta(hours=3, minutes=5),
    )
    ledger.close()

    reopened = ShadowForecastLedger(database)
    with pytest.raises(sqlite3.IntegrityError, match="shadow settlements are immutable"):
        reopened._connection.execute(
            "UPDATE shadow_settlements SET outcome = 0"
        )
    with pytest.raises(sqlite3.IntegrityError, match="shadow settlements are immutable"):
        reopened._connection.execute("DELETE FROM shadow_settlements")
    reopened.close()


def test_conflicting_settlement_replay_is_rejected_without_replacing_original(tmp_path):
    database = tmp_path / "settlement-conflict.sqlite3"
    candidate = _candidate(90)
    benchmark = _candidate(180)
    ledger = ShadowForecastLedger(database)
    _record(ledger, candidate, benchmark)
    kickoff = NOW + timedelta(days=1)
    settled_at = kickoff + timedelta(hours=3)
    retrieved_at = settled_at + timedelta(minutes=5)

    first = ledger.settle_fixture(
        "over_2_5",
        candidate.candidate_id,
        "persistent-fixture",
        outcome=True,
        source_provenance="independent-results:source-a",
        settled_at_utc=settled_at,
        retrieved_at_utc=retrieved_at,
    )
    with pytest.raises(ValueError, match="conflicting shadow settlement"):
        ledger.settle_fixture(
            "over_2_5",
            candidate.candidate_id,
            "persistent-fixture",
            outcome=False,
            source_provenance="independent-results:source-b",
            settled_at_utc=settled_at,
            retrieved_at_utc=retrieved_at,
        )

    evidence = ledger.build_evidence(
        "over_2_5", candidate.candidate_id, benchmark_id=benchmark.candidate_id
    )
    assert evidence["evidence"].settled_count == 1
    assert evidence["evidence_fingerprint"]
    replay = ledger.settle_fixture(
        "over_2_5",
        candidate.candidate_id,
        "persistent-fixture",
        outcome=True,
        source_provenance="independent-results:source-a",
        settled_at_utc=settled_at,
        retrieved_at_utc=retrieved_at,
    )
    assert replay["settlement_fingerprint"] == first["settlement_fingerprint"]
    ledger.close()

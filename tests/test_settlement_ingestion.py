from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.settlement_ingestion import ingest_verified_settlement_batch
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
POLICY = ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"}))


def _candidate(half_life: int) -> StrategyCandidate:
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:settlement-ingestion-test",
        hypothesis=f"Test candidate {half_life}",
    )


def _records(match_id: str, *, home_goals: int = 2, away_goals: int = 1):
    kickoff = NOW + timedelta(days=1)
    return [
        MatchRecord(
            match_id=match_id, kickoff_utc=kickoff, competition="League A",
            home_team="Home", away_team="Away", home_goals=home_goals,
            away_goals=away_goals, source=source,
            retrieved_at_utc=kickoff + timedelta(hours=3, minutes=offset),
        )
        for source, offset in (("provider-a", 0), ("provider-b", 5))
    ]


def _registered_ledger(match_id: str = "fixture-1"):
    ledger = ShadowForecastLedger()
    candidate, benchmark = _candidate(90), _candidate(180)
    kickoff = NOW + timedelta(days=1)
    ledger.record_paired_forecast(
        candidate, benchmark, match_id=match_id, competition="League A",
        home_team="Home", away_team="Away", kickoff_utc=kickoff,
        forecast_at_utc=kickoff - timedelta(hours=2),
        candidate_frozen_at_utc=NOW,
        research_dataset_fingerprint="sha256:" + "a" * 64,
        candidate_probability=0.7, benchmark_probability=0.6,
    )
    return ledger, candidate


def test_batch_ingestion_settles_and_reuses_identical_verified_results():
    ledger, candidate = _registered_ledger()
    records = _records("fixture-1")
    first = ingest_verified_settlement_batch(
        ledger, candidate.market_id, candidate.candidate_id, records, POLICY
    )
    repeated = ingest_verified_settlement_batch(
        ledger, candidate.market_id, candidate.candidate_id, records, POLICY
    )
    assert first.processed_groups == 1
    assert first.newly_settled == ("fixture-1",)
    assert first.settled_count == 1
    assert repeated.already_settled == ("fixture-1",)
    assert repeated.newly_settled == ()
    assert repeated.quarantined == ()
    ledger.close()


def test_batch_quarantines_provider_disagreement_without_settling():
    ledger, candidate = _registered_ledger()
    records = _records("fixture-1")
    records[1] = MatchRecord(
        match_id="fixture-1", kickoff_utc=records[1].kickoff_utc,
        competition="League A", home_team="Home", away_team="Away",
        home_goals=0, away_goals=0, source="provider-b",
        retrieved_at_utc=records[1].retrieved_at_utc,
    )
    report = ingest_verified_settlement_batch(
        ledger, candidate.market_id, candidate.candidate_id, records, POLICY
    )
    assert report.newly_settled == ()
    assert len(report.quarantined) == 1
    assert "disagree on full-time score" in report.quarantined[0].reason
    assert ledger.list_forecasts(candidate.market_id, candidate.candidate_id)
    ledger.close()


def test_batch_separates_missing_forecast_and_duplicate_source_groups():
    ledger, candidate = _registered_ledger()
    records = _records("unregistered")
    duplicate_source = _records("fixture-1")
    duplicate_source[1] = MatchRecord(
        match_id="fixture-1", kickoff_utc=duplicate_source[1].kickoff_utc,
        competition="League A", home_team="Home", away_team="Away",
        home_goals=2, away_goals=1, source="provider-a",
        retrieved_at_utc=duplicate_source[1].retrieved_at_utc,
    )
    report = ingest_verified_settlement_batch(
        ledger, candidate.market_id, candidate.candidate_id,
        records + duplicate_source, POLICY
    )
    assert report.missing_forecasts == ("unregistered",)
    assert len(report.quarantined) == 1
    assert "duplicate independent result source" in report.quarantined[0].reason
    assert report.newly_settled == ()
    ledger.close()


def test_batch_does_not_overwrite_a_prior_settlement_after_later_score_change():
    ledger, candidate = _registered_ledger()
    first = ingest_verified_settlement_batch(
        ledger, candidate.market_id, candidate.candidate_id, _records("fixture-1"), POLICY
    )
    changed = ingest_verified_settlement_batch(
        ledger, candidate.market_id, candidate.candidate_id,
        _records("fixture-1", home_goals=0, away_goals=0), POLICY
    )
    assert first.newly_settled == ("fixture-1",)
    assert changed.newly_settled == ()
    assert len(changed.quarantined) == 1
    assert "conflicting shadow settlement" in changed.quarantined[0].reason
    evidence = ledger.build_evidence(candidate.market_id, candidate.candidate_id)
    assert evidence["settled_fixture_ids"] == ("fixture-1",)
    ledger.close()

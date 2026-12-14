from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.shadow import ShadowForecastLedger
from omegaplus_engine.strategy.shadow_ingestion_pipeline import (
    ingest_and_evaluate_shadow_window,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
POLICY = ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"}))


def _candidate(half_life: int) -> StrategyCandidate:
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:shadow-ingestion-pipeline-test",
        hypothesis=f"Pipeline candidate {half_life}",
    )


def _fixture(ledger: ShadowForecastLedger, match_id: str, kickoff: datetime):
    candidate, benchmark = _candidate(90), _candidate(180)
    ledger.record_paired_forecast(
        candidate, benchmark, match_id=match_id, competition="League A",
        home_team="Home", away_team="Away", kickoff_utc=kickoff,
        forecast_at_utc=kickoff - timedelta(hours=2),
        candidate_frozen_at_utc=NOW,
        research_dataset_fingerprint="sha256:" + "a" * 64,
        candidate_probability=0.7, benchmark_probability=0.6,
    )
    records = [
        MatchRecord(
            match_id=match_id, kickoff_utc=kickoff, competition="League A",
            home_team="Home", away_team="Away", home_goals=2, away_goals=1,
            source=source,
            retrieved_at_utc=kickoff + timedelta(hours=3, minutes=offset),
        )
        for source, offset in (("provider-a", 0), ("provider-b", 5))
    ]
    return candidate, records


def test_pipeline_emits_verified_health_window_after_clean_complete_batch():
    ledger = ShadowForecastLedger()
    kickoff = NOW + timedelta(hours=2)
    candidate, records = _fixture(ledger, "fixture-1", kickoff)
    result = ingest_and_evaluate_shadow_window(
        ledger, candidate.market_id, candidate.candidate_id, records, POLICY,
        benchmark_id=_candidate(180).candidate_id,
        window_start_utc=NOW,
        window_end_utc=NOW + timedelta(days=2),
        minimum_samples=1, bootstrap_replicates=25, block_size=1,
    )
    assert result.status == "evidence_ready"
    assert result.batch.newly_settled == ("fixture-1",)
    assert result.health_window.sample_size == 1
    assert result.blocked_reasons == ()
    ledger.close()


def test_pipeline_blocks_health_evidence_when_any_result_is_quarantined():
    ledger = ShadowForecastLedger()
    kickoff = NOW + timedelta(hours=2)
    candidate, records = _fixture(ledger, "fixture-1", kickoff)
    records[1] = MatchRecord(
        match_id="fixture-1", kickoff_utc=kickoff, competition="League A",
        home_team="Home", away_team="Away", home_goals=0, away_goals=0,
        source="provider-b", retrieved_at_utc=kickoff + timedelta(hours=3, minutes=5),
    )
    result = ingest_and_evaluate_shadow_window(
        ledger, candidate.market_id, candidate.candidate_id, records, POLICY,
        benchmark_id=_candidate(180).candidate_id,
        window_start_utc=NOW, window_end_utc=NOW + timedelta(days=2),
        minimum_samples=1, bootstrap_replicates=25, block_size=1,
    )
    assert result.status == "blocked"
    assert result.health_window is None
    assert result.blocked_reasons == ("batch_contains_quarantined_results",)
    assert ledger.count_settled_forecasts(candidate.market_id, candidate.candidate_id) == 0
    ledger.close()


def test_pipeline_blocks_when_window_sample_is_insufficient():
    ledger = ShadowForecastLedger()
    kickoff = NOW + timedelta(hours=2)
    candidate, records = _fixture(ledger, "fixture-1", kickoff)
    result = ingest_and_evaluate_shadow_window(
        ledger, candidate.market_id, candidate.candidate_id, records, POLICY,
        benchmark_id=_candidate(180).candidate_id,
        window_start_utc=NOW, window_end_utc=NOW + timedelta(days=2),
        minimum_samples=2, bootstrap_replicates=25, block_size=1,
    )
    assert result.status == "blocked"
    assert result.health_window is None
    assert result.blocked_reasons == ("insufficient_verified_settled_window_samples",)
    assert result.batch.newly_settled == ("fixture-1",)
    ledger.close()

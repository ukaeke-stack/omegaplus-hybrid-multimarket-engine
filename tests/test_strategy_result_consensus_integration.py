from datetime import datetime, timedelta, timezone

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.results_verification import ResultSourceTrustPolicy
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.runtime import settle_shadow_forecast_from_consensus_sources
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
NOW = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def candidate(half_life):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:consensus-integration",
        hypothesis=f"Integration candidate {half_life}.",
    )


def source_record(source, kickoff):
    return MatchRecord(
        match_id="fixture-consensus-1",
        kickoff_utc=kickoff,
        competition="Premier Division",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source=source,
        retrieved_at_utc=kickoff + timedelta(hours=3),
    )


def test_independent_source_consensus_flows_into_shadow_settlement_and_evidence():
    ledger = ShadowForecastLedger()
    candidate_item, benchmark = candidate(90), candidate(180)
    kickoff = NOW + timedelta(days=1)
    ledger.record_paired_forecast(
        candidate_item, benchmark,
        match_id="fixture-consensus-1",
        competition="Premier Division",
        home_team="Home FC",
        away_team="Away FC",
        kickoff_utc=kickoff,
        forecast_at_utc=NOW + timedelta(hours=12),
        candidate_frozen_at_utc=NOW,
        research_dataset_fingerprint="sha256:" + "a" * 64,
        candidate_probability=0.72,
        benchmark_probability=0.68,
    )
    result = settle_shadow_forecast_from_consensus_sources(
        ledger,
        candidate_item.market_id,
        candidate_item.candidate_id,
        [source_record("provider-a", kickoff), source_record("provider-b", kickoff)],
        source_policy=ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"})),
    )
    assert result["status"] == "shadow_settlement_from_independent_source_consensus"
    assert result["source_ids"] == ("provider-a", "provider-b")
    assert result["promotion_eligible"] is False
    assert result["deployment_authorized"] is False
    settlement_row = ledger._connection.execute(
        "SELECT source_provenance FROM shadow_settlements WHERE market_id=? AND candidate_id=? AND match_id=?",
        (candidate_item.market_id, candidate_item.candidate_id, "fixture-consensus-1"),
    ).fetchone()
    assert f"fingerprint={result['consensus_fingerprint']}" in settlement_row["source_provenance"]
    assert "policy=result-source-trust-v1" in settlement_row["source_provenance"]
    assert "sources=provider-a,provider-b" in settlement_row["source_provenance"]
    evidence = ledger.build_evidence(
        candidate_item.market_id, candidate_item.candidate_id,
        benchmark_id=benchmark.candidate_id,
    )
    assert evidence["evidence"].settled_count == 1
    assert evidence["settled_fixture_ids"] == ("fixture-consensus-1",)
    ledger.close()

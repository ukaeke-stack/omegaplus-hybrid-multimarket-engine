from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
RESEARCH_FP = "sha256:" + "a" * 64


def candidate(half_life=90, version="git:shadow-test"):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version=version,
        hypothesis=f"Shadow candidate half-life {half_life}.",
    )


def record(ledger, item, benchmark, index, probability=0.7):
    kickoff = NOW + timedelta(days=index + 1)
    return ledger.record_paired_forecast(
        item, benchmark,
        match_id=f"fixture-{index}",
        competition="League A",
        home_team=f"Home {index}",
        away_team=f"Away {index}",
        kickoff_utc=kickoff,
        forecast_at_utc=kickoff - timedelta(hours=2),
        candidate_frozen_at_utc=NOW,
        research_dataset_fingerprint=RESEARCH_FP,
        candidate_probability=probability,
        benchmark_probability=0.6,
    )


def test_paired_forecast_and_settlement_are_idempotent_but_conflicts_fail():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    first = record(ledger, item, benchmark, 0, 0.8)
    repeated = record(ledger, item, benchmark, 0, 0.8)
    assert first["forecast_fingerprint"] == repeated["forecast_fingerprint"]
    assert repeated["status"] == "existing_forecast_reused"
    with pytest.raises(ValueError, match="conflicting candidate shadow forecast"):
        record(ledger, item, benchmark, 0, 0.2)

    kickoff = NOW + timedelta(days=1)
    settlement = ledger.settle_fixture(
        item.market_id, item.candidate_id, "fixture-0",
        outcome=True, source_provenance="official-results:test", settled_at_utc=kickoff + timedelta(hours=3), retrieved_at_utc=kickoff + timedelta(hours=3, minutes=5),
    )
    repeated_settlement = ledger.settle_fixture(
        item.market_id, item.candidate_id, "fixture-0",
        outcome=True, source_provenance="official-results:test", settled_at_utc=kickoff + timedelta(hours=3), retrieved_at_utc=kickoff + timedelta(hours=3, minutes=5),
    )
    assert settlement["settlement_fingerprint"] == repeated_settlement["settlement_fingerprint"]
    assert repeated_settlement["status"] == "existing_settlement_reused"
    with pytest.raises(ValueError, match="conflicting shadow settlement"):
        ledger.settle_fixture(
            item.market_id, item.candidate_id, "fixture-0",
            outcome=False, source_provenance="official-results:test", settled_at_utc=kickoff + timedelta(hours=3), retrieved_at_utc=kickoff + timedelta(hours=3, minutes=5),
        )
    ledger.close()


def test_forecast_must_be_frozen_and_recorded_before_kickoff():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    kickoff = NOW + timedelta(days=1)
    with pytest.raises(ValueError, match="before fixture kickoff"):
        ledger.record_paired_forecast(
            item, benchmark, match_id="late", competition="League A",
            home_team="A", away_team="B", kickoff_utc=kickoff,
            forecast_at_utc=kickoff, candidate_frozen_at_utc=NOW,
            research_dataset_fingerprint=RESEARCH_FP,
            candidate_probability=0.6, benchmark_probability=0.5,
        )
    with pytest.raises(ValueError, match="frozen before"):
        ledger.record_paired_forecast(
            item, benchmark, match_id="not-frozen", competition="League A",
            home_team="A", away_team="B", kickoff_utc=kickoff,
            forecast_at_utc=kickoff - timedelta(hours=2),
            candidate_frozen_at_utc=kickoff - timedelta(hours=1),
            research_dataset_fingerprint=RESEARCH_FP,
            candidate_probability=0.6, benchmark_probability=0.5,
        )
    ledger.close()


def test_settlement_requires_registered_forecast_and_cannot_precede_kickoff():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    with pytest.raises(KeyError, match="no prospective shadow forecast"):
        ledger.settle_fixture(
            item.market_id, item.candidate_id, "missing",
            outcome=True, source_provenance="official-results:test", settled_at_utc=NOW, retrieved_at_utc=NOW + timedelta(minutes=5),
        )
    record(ledger, item, benchmark, 0)
    with pytest.raises(ValueError, match="before kickoff"):
        ledger.settle_fixture(
            item.market_id, item.candidate_id, "fixture-0",
            outcome=True, source_provenance="official-results:test", settled_at_utc=NOW, retrieved_at_utc=NOW + timedelta(minutes=5),
        )
    ledger.close()


def test_shadow_evidence_uses_only_settled_rows_and_returns_partition_fixture_ids():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    for index, probability in enumerate((0.8, 0.3, 0.65, 0.9)):
        record(ledger, item, benchmark, index, probability)
    for index, outcome in enumerate((True, False, True)):
        ledger.settle_fixture(
            item.market_id, item.candidate_id, f"fixture-{index}",
            outcome=outcome,
            source_provenance="official-results:test",
            settled_at_utc=NOW + timedelta(days=index + 1, hours=4),
            retrieved_at_utc=NOW + timedelta(days=index + 1, hours=5),
        )
    result = ledger.build_evidence(item.market_id, item.candidate_id, benchmark_id=benchmark.candidate_id)
    evidence = result["evidence"]
    assert evidence.forecast_count == 4
    assert evidence.settled_count == 3
    assert evidence.candidate_artifact_fingerprint == item.artifact_fingerprint
    assert evidence.benchmark_id == benchmark.candidate_id
    assert evidence.prospective is True and evidence.immutable is True
    assert len(result["forecast_fixture_ids"]) == 4
    assert len(result["settled_fixture_ids"]) == 3
    assert 0 <= evidence.expected_calibration_error <= 1
    assert 0 <= evidence.maximum_calibration_error <= 1
    assert result["candidate_scores"]["brier_score"] >= 0
    assert result["benchmark_scores"]["log_loss"] >= 0
    assert result["forecast_dataset_fingerprint"] != RESEARCH_FP
    assert len(ledger.list_forecasts(item.market_id, item.candidate_id)) == 4
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._connection.execute("DELETE FROM shadow_forecasts")
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._connection.execute("DELETE FROM shadow_settlements")
    ledger.close()


def test_candidate_shadow_cohort_cannot_mix_active_benchmark_identity():
    ledger = ShadowForecastLedger()
    item = candidate()
    benchmark_a = candidate(180)
    benchmark_b = candidate(240)
    record(ledger, item, benchmark_a, 0)
    with pytest.raises(ValueError, match="cannot mix benchmark"):
        record(ledger, item, benchmark_b, 1)
    ledger.close()


def test_evidence_requires_at_least_one_settled_forecast():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    record(ledger, item, benchmark, 0)
    with pytest.raises(ValueError, match="at least one settled"):
        ledger.build_evidence(item.market_id, item.candidate_id)
    ledger.close()



def test_settlement_requires_nonempty_provenance_and_later_retrieval_time():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    record(ledger, item, benchmark, 0)
    settled = NOW + timedelta(days=1, hours=3)
    with pytest.raises(ValueError, match="source_provenance"):
        ledger.settle_fixture(
            item.market_id, item.candidate_id, "fixture-0",
            outcome=True, source_provenance=" ", settled_at_utc=settled,
            retrieved_at_utc=settled + timedelta(minutes=5),
        )
    with pytest.raises(ValueError, match="retrieval cannot precede"):
        ledger.settle_fixture(
            item.market_id, item.candidate_id, "fixture-0",
            outcome=True, source_provenance="official-results:test",
            settled_at_utc=settled, retrieved_at_utc=settled - timedelta(minutes=1),
        )
    ledger.close()



def test_settle_from_canonical_match_record_derives_over_2_5_and_checks_fixture_identity():
    from omegaplus_engine.data.ingest import MatchRecord

    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    record(ledger, item, benchmark, 0)
    kickoff = NOW + timedelta(days=1)
    match = MatchRecord(
        match_id="fixture-0", kickoff_utc=kickoff, competition="League A",
        home_team="Home 0", away_team="Away 0", home_goals=2, away_goals=1,
        source="official-results:test", retrieved_at_utc=kickoff + timedelta(hours=3),
    )
    settled = ledger.settle_from_match_record(item.market_id, item.candidate_id, match)
    assert settled["status"] == "settlement_recorded"
    evidence = ledger.build_evidence(item.market_id, item.candidate_id)
    assert evidence["candidate_scores"]["brier_score"] == pytest.approx((0.7 - 1) ** 2)

    conflicting = MatchRecord(
        match_id="fixture-0", kickoff_utc=kickoff, competition="League A",
        home_team="Different Home", away_team="Away 0", home_goals=0, away_goals=0,
        source="official-results:test", retrieved_at_utc=kickoff + timedelta(hours=3),
    )
    with pytest.raises(ValueError, match="fixture identity"):
        ledger.settle_from_match_record(item.market_id, item.candidate_id, conflicting)
    ledger.close()


def test_settle_from_match_record_rejects_pre_kickoff_or_invalid_scores():
    from omegaplus_engine.data.ingest import MatchRecord

    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    record(ledger, item, benchmark, 0)
    kickoff = NOW + timedelta(days=1)
    early = MatchRecord(
        match_id="fixture-0", kickoff_utc=kickoff, competition="League A",
        home_team="Home 0", away_team="Away 0", home_goals=2, away_goals=1,
        source="results:test", retrieved_at_utc=kickoff - timedelta(minutes=1),
    )
    with pytest.raises(ValueError, match="retrieved before fixture kickoff"):
        ledger.settle_from_match_record(item.market_id, item.candidate_id, early)
    invalid = MatchRecord(
        match_id="fixture-0", kickoff_utc=kickoff, competition="League A",
        home_team="Home 0", away_team="Away 0", home_goals=-1, away_goals=1,
        source="results:test", retrieved_at_utc=kickoff + timedelta(hours=3),
    )
    with pytest.raises(ValueError, match="non-negative integer"):
        ledger.settle_from_match_record(item.market_id, item.candidate_id, invalid)
    ledger.close()



def test_health_window_uses_paired_chronological_block_bootstrap_and_is_deterministic():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    for index in range(30):
        kickoff = NOW + timedelta(days=index + 1)
        record(ledger, item, benchmark, index, 0.78 if index % 3 else 0.22)
        ledger.settle_fixture(
            item.market_id, item.candidate_id, f"fixture-{index}",
            outcome=index % 2 == 0, source_provenance="official-results:test",
            settled_at_utc=kickoff + timedelta(hours=3),
            retrieved_at_utc=kickoff + timedelta(hours=3, minutes=5),
        )
    first = ledger.build_health_window(
        item.market_id, item.candidate_id, benchmark_id=benchmark.candidate_id,
        window_start_utc=NOW, window_end_utc=NOW + timedelta(days=32),
        minimum_samples=20, bootstrap_replicates=300, block_size=4,
    )
    second = ledger.build_health_window(
        item.market_id, item.candidate_id, benchmark_id=benchmark.candidate_id,
        window_start_utc=NOW, window_end_utc=NOW + timedelta(days=32),
        minimum_samples=20, bootstrap_replicates=300, block_size=4,
    )
    assert first == second
    assert first.sample_size == 30
    assert first.candidate_id == item.candidate_id
    assert first.benchmark_candidate_id == benchmark.candidate_id
    assert first.window_end_utc > first.window_start_utc
    assert first.evidence_fingerprint.startswith("sha256:")
    assert -1 <= first.brier_degradation_ci_lower <= 1
    assert first.log_loss_degradation_ci_lower > -100
    assert 0 <= first.expected_calibration_error <= 1
    assert 0 <= first.maximum_calibration_error <= 1
    ledger.close()


def test_health_window_rejects_underpowered_sample_and_invalid_bootstrap_configuration():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    for index in range(3):
        kickoff = NOW + timedelta(days=index + 1)
        record(ledger, item, benchmark, index)
        ledger.settle_fixture(
            item.market_id, item.candidate_id, f"fixture-{index}",
            outcome=index % 2 == 0, source_provenance="results:test",
            settled_at_utc=kickoff + timedelta(hours=3),
            retrieved_at_utc=kickoff + timedelta(hours=4),
        )
    with pytest.raises(ValueError, match="requires at least 10 settled"):
        ledger.build_health_window(
            item.market_id, item.candidate_id, benchmark_id=benchmark.candidate_id,
            window_start_utc=NOW, window_end_utc=NOW + timedelta(days=4),
            minimum_samples=10, bootstrap_replicates=100, block_size=2,
        )
    with pytest.raises(ValueError, match="block_size cannot exceed"):
        ledger.build_health_window(
            item.market_id, item.candidate_id, benchmark_id=benchmark.candidate_id,
            window_start_utc=NOW, window_end_utc=NOW + timedelta(days=4),
            minimum_samples=3, bootstrap_replicates=100, block_size=4,
        )
    ledger.close()


def test_health_window_fingerprint_is_scoped_to_selected_fixture_window():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    for index in range(4):
        kickoff = NOW + timedelta(days=index + 1)
        record(ledger, item, benchmark, index)
        ledger.settle_fixture(
            item.market_id, item.candidate_id, f"fixture-{index}",
            outcome=index % 2 == 0, source_provenance="results:test",
            settled_at_utc=kickoff + timedelta(hours=3),
            retrieved_at_utc=kickoff + timedelta(hours=4),
        )
    first = ledger.build_health_window(
        item.market_id, item.candidate_id, benchmark_id=benchmark.candidate_id,
        window_start_utc=NOW, window_end_utc=NOW + timedelta(days=3),
        minimum_samples=2, bootstrap_replicates=100, block_size=2,
    )
    second = ledger.build_health_window(
        item.market_id, item.candidate_id, benchmark_id=benchmark.candidate_id,
        window_start_utc=NOW, window_end_utc=NOW + timedelta(days=5),
        minimum_samples=2, bootstrap_replicates=100, block_size=2,
    )
    assert first.sample_size == 2
    assert second.sample_size == 4
    assert first.evidence_fingerprint != second.evidence_fingerprint
    ledger.close()

def test_verified_independent_result_consensus_is_retained_in_shadow_settlement():
    from omegaplus_engine.data.ingest import MatchRecord
    from omegaplus_engine.data.results_verification import (
        ResultSourceTrustPolicy,
        reconcile_result_sources,
    )

    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    record(ledger, item, benchmark, 0)
    kickoff = NOW + timedelta(days=1)
    results = [
        MatchRecord(
            match_id="fixture-0", kickoff_utc=kickoff, competition="League A",
            home_team="Home 0", away_team="Away 0", home_goals=2, away_goals=1,
            source=source, retrieved_at_utc=kickoff + timedelta(hours=3, minutes=offset),
        )
        for source, offset in (("provider-a", 0), ("provider-b", 5))
    ]
    consensus = reconcile_result_sources(
        results, ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"})),
    )

    settled = ledger.settle_from_verified_consensus(
        item.market_id, item.candidate_id, consensus,
    )
    row = ledger._connection.execute(
        "SELECT outcome, source_provenance FROM shadow_settlements WHERE market_id=? AND candidate_id=? AND match_id=?",
        (item.market_id, item.candidate_id, "fixture-0"),
    ).fetchone()
    assert settled["status"] == "settlement_recorded"
    assert row["outcome"] == 1
    assert f"fingerprint={consensus.consensus_fingerprint}" in row["source_provenance"]
    assert "sources=provider-a,provider-b" in row["source_provenance"]
    assert "policy=result-source-trust-v1" in row["source_provenance"]
    repeated = ledger.settle_from_verified_consensus(
        item.market_id, item.candidate_id, consensus,
    )
    assert repeated["status"] == "existing_settlement_reused"
    ledger.close()


def test_shadow_consensus_settlement_rejects_unverified_or_tampered_metadata():
    from dataclasses import replace
    from omegaplus_engine.data.ingest import MatchRecord
    from omegaplus_engine.data.results_verification import (
        ResultSourceTrustPolicy,
        reconcile_result_sources,
    )

    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    record(ledger, item, benchmark, 0)
    kickoff = NOW + timedelta(days=1)
    results = [
        MatchRecord(
            match_id="fixture-0", kickoff_utc=kickoff, competition="League A",
            home_team="Home 0", away_team="Away 0", home_goals=2, away_goals=1,
            source=source, retrieved_at_utc=kickoff + timedelta(hours=3),
        )
        for source in ("provider-a", "provider-b")
    ]
    consensus = reconcile_result_sources(
        results, ResultSourceTrustPolicy(frozenset({"provider-a", "provider-b"})),
    )
    with pytest.raises(ValueError, match="VerifiedResultConsensus"):
        ledger.settle_from_verified_consensus(item.market_id, item.candidate_id, object())
    tampered = replace(consensus, source_ids=("provider-a",))
    with pytest.raises(ValueError, match="sorted unique"):
        ledger.settle_from_verified_consensus(item.market_id, item.candidate_id, tampered)
    ledger.close()

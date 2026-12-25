from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
NOW = datetime(2026, 12, 19, 10, 0, tzinfo=UTC)


def _candidate(half_life):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:settled-export-test",
        hypothesis=f"Test candidate {half_life}.",
    )


def test_list_settled_forecasts_exports_only_joined_rows_and_preserves_evidence():
    ledger = ShadowForecastLedger()
    candidate = _candidate(90)
    benchmark = _candidate(180)
    kickoff = NOW + timedelta(days=1)
    ledger.record_paired_forecast(
        candidate, benchmark,
        match_id="settled-fixture",
        competition="Test League",
        home_team="Home",
        away_team="Away",
        kickoff_utc=kickoff,
        forecast_at_utc=NOW,
        candidate_frozen_at_utc=NOW - timedelta(minutes=1),
        research_dataset_fingerprint="sha256:" + "a" * 64,
        candidate_probability=0.72,
        benchmark_probability=0.61,
    )
    ledger.record_paired_forecast(
        candidate, benchmark,
        match_id="pending-fixture",
        competition="Test League",
        home_team="Home 2",
        away_team="Away 2",
        kickoff_utc=kickoff + timedelta(days=1),
        forecast_at_utc=NOW,
        candidate_frozen_at_utc=NOW - timedelta(minutes=1),
        research_dataset_fingerprint="sha256:" + "a" * 64,
        candidate_probability=0.55,
        benchmark_probability=0.5,
    )
    settled_at = kickoff + timedelta(hours=3)
    ledger.settle_fixture(
        "over_2_5", candidate.candidate_id, "settled-fixture",
        outcome=True,
        source_provenance="provider-reference:test",
        settled_at_utc=settled_at,
        retrieved_at_utc=settled_at + timedelta(minutes=2),
    )

    rows = ledger.list_settled_forecasts("over_2_5", candidate.candidate_id)
    assert len(rows) == 1
    row = rows[0]
    assert row["match_id"] == "settled-fixture"
    assert row["benchmark_id"] == benchmark.candidate_id
    assert row["candidate_probability"] == pytest.approx(0.72)
    assert row["benchmark_probability"] == pytest.approx(0.61)
    assert row["candidate_artifact_fingerprint"] == candidate.artifact_fingerprint
    assert row["benchmark_artifact_fingerprint"] == benchmark.artifact_fingerprint
    assert row["outcome"] is True
    assert row["source_provenance"] == "provider-reference:test"
    assert row["settled_at_utc"] == settled_at.isoformat().replace("+00:00", "Z")
    assert row["retrieved_at_utc"] == (settled_at + timedelta(minutes=2)).isoformat().replace("+00:00", "Z")
    assert row["forecast_fingerprint"].startswith("sha256:")
    assert row["settlement_fingerprint"].startswith("sha256:")
    assert "source_authenticated" not in row
    assert ledger.list_settled_forecasts("over_2_5", "unknown-candidate") == []
    ledger.close()


def test_list_settled_forecasts_rejects_blank_scope():
    ledger = ShadowForecastLedger()
    with pytest.raises(ValueError, match="market_id"):
        ledger.list_settled_forecasts(" ", "candidate")
    with pytest.raises(ValueError, match="candidate_id"):
        ledger.list_settled_forecasts("over_2_5", " ")
    ledger.close()

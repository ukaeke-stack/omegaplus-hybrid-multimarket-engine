from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.strategy.shadow_ledger import (
    PairedShadowForecast, ShadowForecastSettlementLedger,
)

UTC = timezone.utc
CUTOFF = datetime(2026, 1, 1, tzinfo=UTC)
FORECAST = CUTOFF + timedelta(days=1)
KICKOFF = CUTOFF + timedelta(days=2)
SETTLED = KICKOFF + timedelta(hours=2)


def forecast(**overrides):
    values = dict(
        fixture_id="fixture-1", market_id="match_result",
        candidate_id="candidate-current", benchmark_candidate_id="candidate-prior",
        forecast_at_utc=FORECAST, fit_cutoff_utc=CUTOFF, kickoff_utc=KICKOFF,
        candidate_probabilities={"home": 0.5, "draw": 0.25, "away": 0.25},
        benchmark_probabilities={"home": 0.4, "draw": 0.3, "away": 0.3},
        code_version="git:test", artifact_fingerprint="sha256:" + "a" * 64,
        competition="Test League", home_team="Home FC", away_team="Away FC",
        source_provenance="forecast-run:test",
    )
    values.update(overrides)
    return PairedShadowForecast(**values)


def test_forecast_pair_is_append_only_and_identical_retry_is_idempotent():
    ledger = ShadowForecastSettlementLedger()
    item = forecast()
    first = ledger.record_pair(item)
    second = ledger.record_pair(item)
    assert first["status"] == "recorded"
    assert second["status"] == "already_recorded"
    with pytest.raises(ValueError, match="conflicting forecast"):
        ledger.record_pair(forecast(candidate_probabilities={"home": 0.6, "draw": 0.2, "away": 0.2}))
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute("DELETE FROM shadow_forecasts")
    ledger.close()


def test_forecast_requires_strict_cutoff_forecast_kickoff_order_and_same_outcome_universe():
    with pytest.raises(ValueError, match="strictly chronological"):
        forecast(fit_cutoff_utc=FORECAST)
    with pytest.raises(ValueError, match="identical outcome universe"):
        forecast(benchmark_probabilities={"home": 1.0})
    with pytest.raises(ValueError, match="sum to 1"):
        forecast(candidate_probabilities={"home": 0.7, "draw": 0.2, "away": 0.2})


def test_settlement_requires_existing_forecast_and_cannot_precede_kickoff():
    ledger = ShadowForecastSettlementLedger()
    with pytest.raises(LookupError, match="no paired shadow forecast"):
        ledger.settle("missing", "match_result", "home", source_provenance="results:test",
                      settled_at_utc=SETTLED, retrieved_at_utc=SETTLED)
    ledger.record_pair(forecast())
    with pytest.raises(ValueError, match="cannot precede fixture kickoff"):
        ledger.settle("fixture-1", "match_result", "home", source_provenance="results:test",
                      settled_at_utc=KICKOFF - timedelta(seconds=1),
                      retrieved_at_utc=KICKOFF + timedelta(hours=1))
    with pytest.raises(ValueError, match="cannot precede settlement"):
        ledger.settle("fixture-1", "match_result", "home", source_provenance="results:test",
                      settled_at_utc=SETTLED, retrieved_at_utc=SETTLED - timedelta(seconds=1))
    ledger.close()


def test_settlement_is_idempotent_immutable_and_joined_to_both_forecasts():
    ledger = ShadowForecastSettlementLedger()
    ledger.record_pair(forecast())
    result = ledger.settle(
        "fixture-1", "match_result", "home", source_provenance="results:test",
        settled_at_utc=SETTLED, retrieved_at_utc=SETTLED + timedelta(minutes=1),
    )
    retry = ledger.settle(
        "fixture-1", "match_result", "home", source_provenance="results:test",
        settled_at_utc=SETTLED, retrieved_at_utc=SETTLED + timedelta(minutes=1),
    )
    assert result["status"] == "settled"
    assert retry["status"] == "already_settled"
    rows = ledger.list_settled_pairs(
        "match_result", candidate_id="candidate-current",
        benchmark_candidate_id="candidate-prior",
    )
    assert len(rows) == 1
    assert rows[0]["outcome_id"] == "home"
    assert rows[0]["candidate_probabilities"]["home"] == 0.5
    with pytest.raises(ValueError, match="conflicting settlement"):
        ledger.settle(
            "fixture-1", "match_result", "draw", source_provenance="results:corrected",
            settled_at_utc=SETTLED, retrieved_at_utc=SETTLED + timedelta(minutes=2),
        )
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        ledger._db.execute("DELETE FROM shadow_settlements")
    ledger.close()


def test_settlement_rejects_outcome_outside_probability_universe():
    ledger = ShadowForecastSettlementLedger()
    ledger.record_pair(forecast())
    with pytest.raises(ValueError, match="outside the forecast outcome universe"):
        ledger.settle(
            "fixture-1", "match_result", "over_2_5", source_provenance="results:test",
            settled_at_utc=SETTLED, retrieved_at_utc=SETTLED,
        )
    ledger.close()

from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
RESEARCH_FP = "sha256:" + "a" * 64


def candidate(half_life=90):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:pagination-test",
        hypothesis=f"Pagination test candidate {half_life}.",
    )


def record(ledger, item, benchmark, index):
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
        candidate_probability=0.55 + index * 0.05,
        benchmark_probability=0.6,
    )


def test_forecast_history_pages_are_stable_and_cohort_scoped():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    for index in range(5):
        record(ledger, item, benchmark, index)

    first = ledger.list_forecasts_page(item.market_id, item.candidate_id, limit=2)
    second = ledger.list_forecasts_page(
        item.market_id, item.candidate_id, limit=2, cursor=first["next_cursor"]
    )
    third = ledger.list_forecasts_page(
        item.market_id, item.candidate_id, limit=2, cursor=second["next_cursor"]
    )

    ids = [row["match_id"] for page in (first, second, third) for row in page["items"]]
    assert ids == [f"fixture-{index}" for index in range(5)]
    assert first["has_more"] is True
    assert second["has_more"] is True
    assert third["has_more"] is False
    assert third["next_cursor"] is None
    assert len(set(ids)) == 5
    ledger.close()


def test_forecast_history_pages_reject_bad_limits_and_foreign_cursors():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    record(ledger, item, benchmark, 0)
    record(ledger, item, benchmark, 1)
    page = ledger.list_forecasts_page(item.market_id, item.candidate_id, limit=1)

    with pytest.raises(ValueError, match="between 1 and 100"):
        ledger.list_forecasts_page(item.market_id, item.candidate_id, limit=0)
    with pytest.raises(ValueError, match="malformed"):
        ledger.list_forecasts_page(item.market_id, item.candidate_id, cursor="not-a-cursor")
    with pytest.raises(ValueError, match="does not match"):
        ledger.list_forecasts_page("another-market", item.candidate_id, cursor=page["next_cursor"])

    ledger.close()

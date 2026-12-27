from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from omegaplus_engine.markets.opportunity import (
    FixtureSnapshot, MarketOfferSnapshot, SelectionForecast,
)
from omegaplus_engine.markets.search import run_fixture_first_search


NOW = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)


def make_fixture(fixture_id="fx-1"):
    return FixtureSnapshot(
        fixture_id=fixture_id, competition="League", home_team="Home", away_team="Away",
        kickoff_utc=NOW + timedelta(hours=3), observed_at_utc=NOW - timedelta(minutes=1),
        source_id="fixture-source", identity_verified=True,
    )


def make_offer(offer_id="o-1", fixture_id="fx-1", market_id="total_goals",
               family="goals_total", line="2.5", selection="over", odds="2.1"):
    return MarketOfferSnapshot(
        offer_id=offer_id, fixture_id=fixture_id, provider_id="odds-source",
        bookmaker="bookmaker", market_family=family, market_id=market_id,
        selection=selection, line=line, period="full_time", decimal_odds=odds,
        quoted_at_utc=NOW - timedelta(seconds=10), retrieved_at_utc=NOW - timedelta(seconds=5),
        settlement_rules_id="regulation-v1", settlement_model="binary_win_loss",
        source_authorized=True,
    )


def make_forecast(fixture_id="fx-1", market_id="total_goals", line="2.50",
                  selection="over", probability=0.6):
    return SelectionForecast(
        fixture_id=fixture_id, market_id=market_id, selection=selection, line=line,
        probability=probability, lower_probability=probability - 0.03,
        upper_probability=probability + 0.03, model_id="model", model_version="1",
        generated_at_utc=NOW - timedelta(seconds=2),
        feature_cutoff_utc=NOW - timedelta(seconds=20),
        model_status="validated", calibration_status="calibrated",
        evidence_reference="features:abc",
    )


def test_fixture_first_search_scores_multiple_market_families_without_preference():
    fixtures = (make_fixture(), make_fixture("fx-2"))
    offers = (
        make_offer("goals", "fx-1", "total_goals", "goals_total", "2.5"),
        make_offer("corners", "fx-1", "corners_total", "corners_total", "9.5", odds="1.9"),
        make_offer("shots", "fx-2", "shots_total", "shots_total", "20.5", odds="2.0"),
    )
    forecasts = (
        make_forecast("fx-1", "total_goals", "2.50"),
        make_forecast("fx-1", "corners_total", "9.5", probability=0.58),
        make_forecast("fx-2", "shots_total", "20.50", probability=0.57),
    )
    result = run_fixture_first_search(
        fixtures, offers, forecasts, as_of_utc=NOW,
        evidence_quality_by_fixture={"fx-1": 0.9, "fx-2": 0.8},
    )
    assert result.fixture_count == 2
    assert result.offers_received == result.offers_scored == 3
    assert result.offers_unscored == 0
    assert result.eligible_count == 3
    assert result.market_family_counts == {
        "corners_total": 1, "goals_total": 1, "shots_total": 1,
    }
    assert result.fixtures[0].offers_discovered == 2
    assert result.fixtures[1].offers_discovered == 1


def test_unmatched_market_line_and_unknown_fixture_are_counted_not_guessed():
    result = run_fixture_first_search(
        (make_fixture(),),
        (make_offer("wrong-line", line="3.5"), make_offer("unknown-fixture", fixture_id="fx-404")),
        (make_forecast(line="2.5"),),
        as_of_utc=NOW, evidence_quality_by_fixture={"fx-1": 0.9},
    )
    assert result.offers_received == 2
    assert result.offers_scored == 0
    assert result.offers_unscored == 2
    assert result.eligible_count == 0


def test_duplicate_fixture_or_offer_identity_is_rejected():
    with pytest.raises(ValueError, match="fixture snapshot IDs"):
        run_fixture_first_search(
            (make_fixture(), make_fixture()), (), (), as_of_utc=NOW,
            evidence_quality_by_fixture={},
        )
    with pytest.raises(ValueError, match="offer IDs"):
        run_fixture_first_search(
            (make_fixture(),), (make_offer(), make_offer()), (), as_of_utc=NOW,
            evidence_quality_by_fixture={},
        )


def test_ambiguous_duplicate_forecasts_are_not_arbitrarily_selected():
    result = run_fixture_first_search(
        (make_fixture(),), (make_offer(),),
        (make_forecast(), make_forecast()), as_of_utc=NOW,
        evidence_quality_by_fixture={"fx-1": 0.9},
    )
    assert result.offers_scored == 0
    assert result.offers_unscored == 1

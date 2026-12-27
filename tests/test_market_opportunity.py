from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from omegaplus_engine.markets.opportunity import (
    FixtureSnapshot,
    MarketOfferSnapshot,
    OpportunityPolicy,
    SelectionForecast,
    evaluate_opportunity,
    rank_opportunities,
)


NOW = datetime(2026, 12, 27, 10, 0, tzinfo=timezone.utc)
KICKOFF = NOW + timedelta(hours=2)


def fixture(**overrides):
    values = dict(
        fixture_id="fx-1", competition="Premier League", home_team="Home",
        away_team="Away", kickoff_utc=KICKOFF, observed_at_utc=NOW - timedelta(minutes=10),
        source_id="fixture-feed", identity_verified=True,
    )
    values.update(overrides)
    return FixtureSnapshot(**values)


def offer(**overrides):
    values = dict(
        offer_id="offer-1", fixture_id="fx-1", provider_id="odds-feed",
        bookmaker="bookmaker-a", market_family="goals_total", market_id="goals_over_under",
        selection="over", line="2.50", period="full_time", decimal_odds="2.10",
        quoted_at_utc=NOW - timedelta(seconds=20), retrieved_at_utc=NOW - timedelta(seconds=10),
        settlement_rules_id="90m-v1", settlement_model="binary_win_loss",
        source_authorized=True, available=True,
    )
    values.update(overrides)
    return MarketOfferSnapshot(**values)


def forecast(**overrides):
    values = dict(
        fixture_id="fx-1", market_id="goals_over_under", selection="over", line=Decimal("2.5"),
        probability=0.55, lower_probability=0.51, upper_probability=0.59,
        model_id="goal-model", model_version="1.2.0", generated_at_utc=NOW - timedelta(seconds=5),
        feature_cutoff_utc=NOW - timedelta(seconds=30), model_status="validated",
        calibration_status="calibrated", evidence_reference="snapshot:abc123",
    )
    values.update(overrides)
    return SelectionForecast(**values)


def test_evaluation_matches_fixture_market_selection_and_exact_numeric_line():
    result = evaluate_opportunity(
        fixture(), offer(), forecast(), as_of_utc=NOW, evidence_quality=0.9,
        policy=OpportunityPolicy(),
    )
    assert result.eligible
    assert result.line == Decimal("2.5")
    assert result.probability == 0.55
    assert result.implied_probability == pytest.approx(1 / 2.1)
    assert result.expected_value_per_unit == pytest.approx(0.155)
    assert result.conservative_expected_value_per_unit == pytest.approx(0.071)


def test_stale_quote_is_rejected_even_when_model_probability_is_high():
    stale = offer(quoted_at_utc=NOW - timedelta(minutes=20),
                  retrieved_at_utc=NOW - timedelta(minutes=19))
    result = evaluate_opportunity(
        fixture(), stale, forecast(probability=0.9, lower_probability=0.85, upper_probability=0.95),
        as_of_utc=NOW, evidence_quality=1.0,
    )
    assert not result.eligible
    assert "stale_market_quote" in result.rejection_reasons


def test_research_model_cannot_be_published_under_default_policy():
    result = evaluate_opportunity(
        fixture(), offer(), forecast(model_status="research"),
        as_of_utc=NOW, evidence_quality=0.9,
    )
    assert not result.eligible
    assert "model_not_validated" in result.rejection_reasons


def test_uncalibrated_model_cannot_be_published_under_default_policy():
    result = evaluate_opportunity(
        fixture(), offer(), forecast(calibration_status="uncalibrated"),
        as_of_utc=NOW, evidence_quality=0.9,
    )
    assert not result.eligible
    assert "probability_not_calibrated" in result.rejection_reasons


def test_offer_for_another_fixture_or_another_line_is_rejected():
    result = evaluate_opportunity(
        fixture(), offer(fixture_id="fx-2", line="3.5"),
        forecast(), as_of_utc=NOW, evidence_quality=0.9,
    )
    assert not result.eligible
    assert "fixture_identity_mismatch" in result.rejection_reasons
    assert "offer_forecast_line_mismatch" in result.rejection_reasons


def test_unsupported_push_or_half_settlement_is_not_treated_as_binary():
    result = evaluate_opportunity(
        fixture(), offer(settlement_model="asian_quarter_line"),
        forecast(), as_of_utc=NOW, evidence_quality=0.9,
    )
    assert not result.eligible
    assert "unsupported_settlement_model" in result.rejection_reasons


def test_offer_without_rights_or_with_unverified_fixture_is_rejected():
    result = evaluate_opportunity(
        fixture(identity_verified=False), offer(source_authorized=False),
        forecast(), as_of_utc=NOW, evidence_quality=0.9,
    )
    assert not result.eligible
    assert "offer_source_not_authorized" in result.rejection_reasons
    assert "fixture_identity_not_verified" in result.rejection_reasons


def test_forecast_after_kickoff_or_after_evaluation_time_is_rejected():
    after_kickoff = forecast(
        generated_at_utc=KICKOFF + timedelta(seconds=1),
        feature_cutoff_utc=KICKOFF,
    )
    result = evaluate_opportunity(
        fixture(), offer(), after_kickoff, as_of_utc=NOW, evidence_quality=0.9,
    )
    assert not result.eligible
    assert "forecast_not_available_before_evaluation_or_kickoff" in result.rejection_reasons


def test_probability_and_value_rankings_are_distinct_and_deterministic():
    low_odds = evaluate_opportunity(
        fixture(fixture_id="fx-low"), offer(offer_id="low", fixture_id="fx-low",
        decimal_odds="1.25"), forecast(fixture_id="fx-low", probability=0.8,
        lower_probability=0.75, upper_probability=0.85), as_of_utc=NOW, evidence_quality=0.9,
    )
    high_value = evaluate_opportunity(
        fixture(fixture_id="fx-high"), offer(offer_id="high", fixture_id="fx-high",
        decimal_odds="3.0"), forecast(fixture_id="fx-high", probability=0.5,
        lower_probability=0.45, upper_probability=0.55), as_of_utc=NOW, evidence_quality=0.9,
    )
    # The low-odds selection has zero point-estimate EV but negative
    # conservative EV, so the default publication policy correctly rejects it.
    assert low_odds.expected_value_per_unit == pytest.approx(0.0)
    assert not low_odds.eligible
    ranked = rank_opportunities((low_odds, high_value))
    assert ranked["by_probability"][0].fixture_id == "fx-high"
    assert ranked["by_value"][0].fixture_id == "fx-high"
    assert {row.fixture_id for row in ranked["rejected"]} == {"fx-low"}


def test_decimal_odds_must_be_valid_and_greater_than_one():
    with pytest.raises(ValueError):
        offer(decimal_odds="1.0")
    with pytest.raises(ValueError):
        offer(decimal_odds=2.2)


def test_quote_timestamp_cannot_be_after_retrieval_timestamp():
    with pytest.raises(ValueError):
        offer(quoted_at_utc=NOW, retrieved_at_utc=NOW - timedelta(seconds=1))


def test_fixture_observation_after_kickoff_is_rejected():
    with pytest.raises(ValueError):
        fixture(observed_at_utc=KICKOFF + timedelta(seconds=1))

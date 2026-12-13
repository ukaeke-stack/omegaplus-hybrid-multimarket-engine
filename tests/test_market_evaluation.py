from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from omegaplus_engine.data.forecast_quote_linkage import ForecastQuoteLink
from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.evaluation.market_evaluation import (
    ModelMarketForecast,
    SettledMarketOutcome,
    evaluate_settled_market_snapshots,
)


T = datetime(2026, 2, 1, 12, tzinfo=timezone.utc)


def quote(selection, odds):
    return MarketQuote(
        match_id="m1", source="feed", bookmaker="book", market="match_winner",
        selection=selection, period="full_time", line=None,
        decimal_odds=Decimal(str(odds)), quote_phase="snapshot",
        quoted_at_utc=T - timedelta(hours=1),
        retrieved_at_utc=T - timedelta(minutes=30),
    )


def link():
    return ForecastQuoteLink(
        match_id="m1", forecast_generated_at_utc=T - timedelta(minutes=20),
        forecast_source="archive", forecast_source_record_id="f1",
        quote_source="feed", bookmaker="book", market="match_winner",
        period="full_time", line=None, quote_phase="snapshot",
        quoted_at_utc=T - timedelta(hours=1),
        retrieved_at_utc=T - timedelta(minutes=30),
        quotes=(quote("home", 2.0), quote("draw", 3.2), quote("away", 4.0)),
    )


def model(probabilities=None):
    return ModelMarketForecast(
        match_id="m1", forecast_source_record_id="f1", quote_source="feed",
        bookmaker="book", market="match_winner", period="full_time",
        line=None, quote_phase="snapshot", quoted_at_utc=T - timedelta(hours=1),
        probabilities=probabilities or {"home": 0.5, "draw": 0.3, "away": 0.2},
    )


def settlement(winner="home", **changes):
    values = dict(
        match_id="m1", quote_source="feed", bookmaker="book",
        market="match_winner", period="full_time", line=None,
        quote_phase="snapshot", quoted_at_utc=T - timedelta(hours=1),
        settled_at_utc=T + timedelta(hours=3), settlement_source="results-feed",
        settlement_record_id="r1", winning_selection=winner,
    )
    values.update(changes)
    return SettledMarketOutcome(**values)


def test_joins_forecast_quotes_and_settlement_on_exact_snapshot_identity():
    result = evaluate_settled_market_snapshots([link()], [model()], [settlement()])
    assert result["coverage"]["matched_settled_snapshots"] == 1
    assert result["coverage"]["selection_rows"] == 3
    home = next(row for row in result["rows"] if row.selection == "home")
    assert home.won is True
    assert home.realized_net_return_per_unit == Decimal("1.0")
    assert home.expected_net_return_per_unit == pytest.approx(0.0)
    assert result["market_probability_metrics"][0]["observations"] == 1
    assert result["market_probability_metrics"][0]["accuracy"] == pytest.approx(1.0)


def test_reports_missing_probability_and_settlement_coverage_separately():
    result = evaluate_settled_market_snapshots([link()], [], [])
    assert result["coverage"]["missing_both_snapshots"] == 1
    assert result["coverage"]["selection_rows"] == 0


def test_rejects_duplicate_model_snapshot():
    with pytest.raises(ValueError, match="duplicate model market forecast"):
        evaluate_settled_market_snapshots([link()], [model(), model()], [settlement()])


def test_rejects_probability_contract_mismatch():
    with pytest.raises(ValueError, match="must match exactly"):
        evaluate_settled_market_snapshots(
            [link()], [model({"home": 0.6, "away": 0.4})], [settlement()]
        )


def test_rejects_unsupported_push_or_asian_settlement():
    with pytest.raises(ValueError, match="standard win_loss"):
        evaluate_settled_market_snapshots(
            [link()], [model()], [settlement(settlement_type="push")]
        )


def test_rejects_settlement_before_quote_time():
    with pytest.raises(ValueError, match="cannot precede"):
        evaluate_settled_market_snapshots(
            [link()], [model()], [settlement(settled_at_utc=T - timedelta(hours=2))]
        )


def test_rejects_winner_not_in_market_contract():
    with pytest.raises(ValueError, match="not present"):
        evaluate_settled_market_snapshots(
            [link()], [model()], [settlement(winner="over") ]
        )


def test_does_not_join_different_bookmaker_or_quote_time():
    wrong = ModelMarketForecast(
        match_id="m1", forecast_source_record_id="f1", quote_source="feed",
        bookmaker="other-book", market="match_winner", period="full_time",
        line=None, quote_phase="snapshot", quoted_at_utc=T - timedelta(hours=1),
        probabilities={"home": 0.5, "draw": 0.3, "away": 0.2},
    )
    result = evaluate_settled_market_snapshots([link()], [wrong], [settlement()])
    assert result["coverage"]["missing_model_probability_snapshots"] == 1
    assert result["coverage"]["selection_rows"] == 0

def test_rejects_quote_retrieved_after_forecast_cutoff():
    late_quote = MarketQuote(
        match_id="m1", source="feed", bookmaker="book", market="match_winner",
        selection="home", period="full_time", line=None,
        decimal_odds=Decimal("2.0"), quote_phase="snapshot",
        quoted_at_utc=T - timedelta(hours=1),
        retrieved_at_utc=T - timedelta(minutes=10),
    )
    late_link = ForecastQuoteLink(
        match_id="m1", forecast_generated_at_utc=T - timedelta(minutes=20),
        forecast_source="archive", forecast_source_record_id="f1",
        quote_source="feed", bookmaker="book", market="match_winner",
        period="full_time", line=None, quote_phase="snapshot",
        quoted_at_utc=T - timedelta(hours=1),
        retrieved_at_utc=T - timedelta(minutes=10), quotes=(late_quote,),
    )
    with pytest.raises(ValueError, match="retrieved after"):
        evaluate_settled_market_snapshots([late_link], [model()], [settlement()])

def test_keeps_different_correct_score_selection_contracts_separate():
    first_link = ForecastQuoteLink(
        match_id="m1", forecast_generated_at_utc=T - timedelta(minutes=20),
        forecast_source="archive", forecast_source_record_id="f1",
        quote_source="feed", bookmaker="book", market="correct_score",
        period="full_time", line=None, quote_phase="snapshot",
        quoted_at_utc=T - timedelta(hours=1),
        retrieved_at_utc=T - timedelta(minutes=30),
        quotes=(
            MarketQuote(match_id="m1", source="feed", bookmaker="book", market="correct_score",
                selection="1-0", period="full_time", line=None, decimal_odds=Decimal("3.0"),
                quote_phase="snapshot", quoted_at_utc=T - timedelta(hours=1),
                retrieved_at_utc=T - timedelta(minutes=30)),
            MarketQuote(match_id="m1", source="feed", bookmaker="book", market="correct_score",
                selection="other", period="full_time", line=None, decimal_odds=Decimal("1.5"),
                quote_phase="snapshot", quoted_at_utc=T - timedelta(hours=1),
                retrieved_at_utc=T - timedelta(minutes=30)),
        ),
    )
    second_link = ForecastQuoteLink(
        match_id="m2", forecast_generated_at_utc=T - timedelta(minutes=20),
        forecast_source="archive", forecast_source_record_id="f2",
        quote_source="feed", bookmaker="book", market="correct_score",
        period="full_time", line=None, quote_phase="snapshot",
        quoted_at_utc=T - timedelta(hours=1),
        retrieved_at_utc=T - timedelta(minutes=30),
        quotes=(
            MarketQuote(match_id="m2", source="feed", bookmaker="book", market="correct_score",
                selection="2-1", period="full_time", line=None, decimal_odds=Decimal("4.0"),
                quote_phase="snapshot", quoted_at_utc=T - timedelta(hours=1),
                retrieved_at_utc=T - timedelta(minutes=30)),
            MarketQuote(match_id="m2", source="feed", bookmaker="book", market="correct_score",
                selection="0-0", period="full_time", line=None, decimal_odds=Decimal("5.0"),
                quote_phase="snapshot", quoted_at_utc=T - timedelta(hours=1),
                retrieved_at_utc=T - timedelta(minutes=30)),
            MarketQuote(match_id="m2", source="feed", bookmaker="book", market="correct_score",
                selection="other", period="full_time", line=None, decimal_odds=Decimal("1.4"),
                quote_phase="snapshot", quoted_at_utc=T - timedelta(hours=1),
                retrieved_at_utc=T - timedelta(minutes=30)),
        ),
    )
    forecasts = [
        ModelMarketForecast(match_id="m1", forecast_source_record_id="f1",
            quote_source="feed", bookmaker="book", market="correct_score",
            period="full_time", line=None, quote_phase="snapshot",
            quoted_at_utc=T - timedelta(hours=1), probabilities={"1-0": 0.4, "other": 0.6}),
        ModelMarketForecast(match_id="m2", forecast_source_record_id="f2",
            quote_source="feed", bookmaker="book", market="correct_score",
            period="full_time", line=None, quote_phase="snapshot",
            quoted_at_utc=T - timedelta(hours=1), probabilities={"2-1": 0.3, "0-0": 0.2, "other": 0.5}),
    ]
    outcomes = [
        SettledMarketOutcome(match_id="m1", quote_source="feed", bookmaker="book",
            market="correct_score", period="full_time", line=None, quote_phase="snapshot",
            quoted_at_utc=T - timedelta(hours=1), settled_at_utc=T + timedelta(hours=3),
            settlement_source="results-feed", settlement_record_id="r1", winning_selection="other"),
        SettledMarketOutcome(match_id="m2", quote_source="feed", bookmaker="book",
            market="correct_score", period="full_time", line=None, quote_phase="snapshot",
            quoted_at_utc=T - timedelta(hours=1), settled_at_utc=T + timedelta(hours=3),
            settlement_source="results-feed", settlement_record_id="r2", winning_selection="2-1"),
    ]
    result = evaluate_settled_market_snapshots([first_link, second_link], forecasts, outcomes)
    contracts = {tuple(item["identity"]["selection_contract"]) for item in result["market_probability_metrics"]}
    assert contracts == {("1-0", "other"), ("0-0", "2-1", "other")}
    assert len(result["market_probability_metrics"]) == 2


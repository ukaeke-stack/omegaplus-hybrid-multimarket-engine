from dataclasses import replace
from types import SimpleNamespace
from datetime import datetime, timedelta, timezone
from decimal import Decimal

from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.data.forecast_quote_linkage import link_forecasts_to_quote_snapshots_as_of


T = datetime(2026, 1, 1, 12, tzinfo=timezone.utc)


def forecast():
    return SimpleNamespace(
        match_id="fixture-1",
        forecast_generated_at_utc=T,
        model_fit_cutoff_utc=T - timedelta(days=1),
        home_expected_goals=1.4,
        away_expected_goals=1.1,
        source="archive",
        source_record_id="forecast-1",
        archive_retrieved_at_utc=T + timedelta(days=1),
    )


def quote(selection, odds, *, quoted=T - timedelta(minutes=5), retrieved=None, **changes):
    values = dict(
        match_id="fixture-1", source="feed-a", bookmaker="book-a",
        market="match_winner", selection=selection, period="full_time",
        line=None, decimal_odds=Decimal(str(odds)), quote_phase="snapshot",
        quoted_at_utc=quoted,
        retrieved_at_utc=retrieved or quoted,
    )
    values.update(changes)
    return MarketQuote(**values)


def book(quoted=T - timedelta(minutes=5), retrieved=None):
    return [
        quote("home", 2.1, quoted=quoted, retrieved=retrieved),
        quote("draw", 3.2, quoted=quoted, retrieved=retrieved),
        quote("away", 3.8, quoted=quoted, retrieved=retrieved),
    ]


def test_links_latest_complete_snapshot_available_at_decision_time():
    older = book(quoted=T - timedelta(minutes=10))
    newer = book()
    links = link_forecasts_to_quote_snapshots_as_of(
        [forecast()], older + newer, expected_selections=("home", "draw", "away")
    )
    assert len(links) == 1
    assert links[0].quoted_at_utc == T - timedelta(minutes=5)
    assert {q.selection for q in links[0].quotes} == {"home", "draw", "away"}


def test_rejects_quotes_retrieved_after_forecast_even_if_provider_timestamp_is_earlier():
    rows = book(retrieved=T + timedelta(seconds=1))
    assert link_forecasts_to_quote_snapshots_as_of(
        [forecast()], rows, expected_selections=("home", "draw", "away")
    ) == ()


def test_omits_incomplete_snapshot_instead_of_mixing_timestamps():
    rows = book()
    rows.pop()
    rows.append(quote("away", 3.8, quoted=T - timedelta(minutes=4)))
    assert link_forecasts_to_quote_snapshots_as_of(
        [forecast()], rows, expected_selections=("home", "draw", "away")
    ) == ()


def test_requires_exact_expected_outcome_contract():
    rows = book()
    assert link_forecasts_to_quote_snapshots_as_of(
        [forecast()], rows, expected_selections=("home", "away")
    ) == ()


def test_rejects_duplicate_expected_selections():
    import pytest
    with pytest.raises(ValueError, match="unique"):
        link_forecasts_to_quote_snapshots_as_of(
            [forecast()], book(), expected_selections=("home", "home")
        )



def test_rejects_naive_forecast_decision_timestamp():
    import pytest
    row = forecast()
    row.forecast_generated_at_utc = T.replace(tzinfo=None)
    with pytest.raises(ValueError, match="timezone-aware"):
        link_forecasts_to_quote_snapshots_as_of(
            [row], book(), expected_selections=("home", "draw", "away")
        )

def test_does_not_link_quotes_for_another_fixture():
    rows = [replace(q, match_id="other") for q in book()]
    assert link_forecasts_to_quote_snapshots_as_of(
        [forecast()], rows, expected_selections=("home", "draw", "away")
    ) == ()

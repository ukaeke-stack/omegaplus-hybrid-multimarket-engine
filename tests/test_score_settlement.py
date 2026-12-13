from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from omegaplus_engine.data.market_odds import MarketQuote
from omegaplus_engine.evaluation.score_settlement import (
    MatchScoreResult,
    settle_score_based_market,
)

T = datetime(2026, 4, 2, 18, tzinfo=timezone.utc)


def result(**changes):
    values = dict(
        match_id="fixture-1", full_time_home_goals=2, full_time_away_goals=1,
        first_half_home_goals=1, first_half_away_goals=0,
        settled_at_utc=T + timedelta(hours=2),
        settlement_source="verified-results", settlement_record_id="result-1",
    )
    values.update(changes)
    return MatchScoreResult(**values)


def quotes(market, selections, *, line=None, period="full_time"):
    return tuple(MarketQuote(
        match_id="fixture-1", source="feed", bookmaker="book", market=market,
        selection=selection, period=period, line=line,
        decimal_odds=Decimal("2.0"), quote_phase="snapshot",
        quoted_at_utc=T, retrieved_at_utc=T + timedelta(minutes=1),
    ) for selection in selections)


def test_settles_match_winner():
    outcome = settle_score_based_market(quotes("match_result_1x2", ["home", "draw", "away"]), result())
    assert outcome.winning_selection == "home"


def test_settles_double_chance():
    outcome = settle_score_based_market(
        quotes("double_chance", ["home_or_draw", "home_or_away", "draw_or_away"]), result()
    )
    assert outcome.winning_selection == "home_or_draw"


def test_settles_over_under_half_line():
    outcome = settle_score_based_market(
        quotes("over_2_5", ["over", "under"], line=Decimal("2.5")), result()
    )
    assert outcome.winning_selection == "over"


def test_settles_btts():
    outcome = settle_score_based_market(
        quotes("both_teams_to_score", ["yes", "no"]), result()
    )
    assert outcome.winning_selection == "yes"


def test_settles_first_half_market_from_first_half_score():
    outcome = settle_score_based_market(
        quotes("half_time_result", ["home", "draw", "away"], period="first_half"), result()
    )
    assert outcome.winning_selection == "home"


def test_settles_correct_score_and_requires_actual_score_selection():
    outcome = settle_score_based_market(
        quotes("correct_score", ["2-1", "1-0", "0-0", "other"]), result()
    )
    assert outcome.winning_selection == "2-1"


def test_rejects_integer_total_line_because_push_is_possible():
    with pytest.raises(ValueError, match="integer lines can push"):
        settle_score_based_market(
            quotes("over_2_5", ["over", "under"], line=Decimal("2")), result()
        )


def test_rejects_unmatched_result_fixture():
    with pytest.raises(ValueError, match="IDs must match"):
        settle_score_based_market(
            quotes("match_result_1x2", ["home", "draw", "away"]),
            result(match_id="different-fixture"),
        )


def test_rejects_unsupported_market_instead_of_guessing():
    with pytest.raises(ValueError, match="unsupported"):
        settle_score_based_market(quotes("asian_handicap", ["home", "away"], line=Decimal("-0.5")), result())


def test_rejects_incomplete_market_selection_set():
    with pytest.raises(ValueError, match="requires selections"):
        settle_score_based_market(quotes("match_result_1x2", ["home", "away"]), result())


def test_rejects_mixed_quote_snapshots():
    rows = list(quotes("match_result_1x2", ["home", "draw", "away"]))
    rows[1] = MarketQuote(
        match_id="fixture-1", source="feed", bookmaker="book", market="match_result_1x2",
        selection="draw", period="full_time", line=None, decimal_odds=Decimal("2.0"),
        quote_phase="snapshot", quoted_at_utc=T + timedelta(seconds=1),
        retrieved_at_utc=T + timedelta(minutes=1),
    )
    with pytest.raises(ValueError, match="one exact snapshot"):
        settle_score_based_market(rows, result())


def test_rejects_invalid_score_values():
    with pytest.raises(ValueError, match="non-negative integer"):
        result(full_time_home_goals=True)

def test_correct_score_unlisted_result_settles_to_other_bucket():
    outcome = settle_score_based_market(
        quotes("correct_score", ["2-1", "1-0", "0-0", "other"]),
        result(full_time_home_goals=4, full_time_away_goals=2),
    )
    assert outcome.winning_selection == "other"


def test_correct_score_requires_exhaustive_other_bucket():
    with pytest.raises(ValueError, match="other bucket"):
        settle_score_based_market(
            quotes("correct_score", ["2-1", "1-0", "0-0"]), result()
        )

def test_rejects_first_half_score_above_full_time_score():
    with pytest.raises(ValueError, match="first-half goals cannot exceed"):
        result(first_half_home_goals=3)


def test_rejects_settlement_before_quote_snapshot():
    rows = quotes("match_result_1x2", ["home", "draw", "away"])
    with pytest.raises(ValueError, match="cannot precede the quote snapshot"):
        settle_score_based_market(
            rows,
            result(settled_at_utc=T - timedelta(seconds=1)),
        )



@pytest.mark.parametrize(
    ("home_goals", "away_goals"),
    [(2, 1), (1, 2), (2, 2), (0, 0)],
)
def test_rejects_combined_team_total_books_for_every_score(home_goals, away_goals):
    with pytest.raises(ValueError, match="separate line-specific home-team and away-team"):
        settle_score_based_market(
            quotes(
                "team_total_goals",
                ["home_over", "home_under", "away_over", "away_under"],
                line=Decimal("1.5"),
            ),
            result(
                full_time_home_goals=home_goals,
                full_time_away_goals=away_goals,
                first_half_home_goals=0,
                first_half_away_goals=0,
            ),
        )


@pytest.mark.parametrize(
    ("market", "home_goals", "away_goals", "expected"),
    [
        ("home_team_over_1_5", 2, 0, "over"),
        ("home_team_over_1_5", 1, 3, "under"),
        ("away_team_over_1_5", 0, 2, "over"),
        ("away_team_over_1_5", 3, 1, "under"),
    ],
)
def test_settles_home_and_away_team_totals_as_separate_two_way_markets(
    market, home_goals, away_goals, expected
):
    outcome = settle_score_based_market(
        quotes(market, ["over", "under"], line=Decimal("1.5")),
        result(
            full_time_home_goals=home_goals,
            full_time_away_goals=away_goals,
            first_half_home_goals=0,
            first_half_away_goals=0,
        ),
    )
    assert outcome.market == market
    assert outcome.winning_selection == expected


def test_team_total_market_rejects_non_two_way_selection_set():
    with pytest.raises(ValueError, match="exactly over and under"):
        settle_score_based_market(
            quotes("home_team_over_1_5", ["over", "under", "push"], line=Decimal("1.5")),
            result(),
        )


@pytest.mark.parametrize(
    ("market", "line"),
    [
        ("home_team_over_1_5", Decimal("2.5")),
        ("away_team_over_2_5", Decimal("1.5")),
    ],
)
def test_team_total_market_id_must_match_its_catalogue_line(market, line):
    with pytest.raises(ValueError, match="catalogue contract for line"):
        settle_score_based_market(
            quotes(market, ["over", "under"], line=line),
            result(),
        )


@pytest.mark.parametrize(
    "market",
    ["home_team_total_goals", "away_team_total_goals"],
)
def test_rejects_generic_team_total_ids_without_catalogue_line_identity(market):
    with pytest.raises(ValueError, match="not catalogue contracts"):
        settle_score_based_market(
            quotes(market, ["over", "under"], line=Decimal("1.5")),
            result(),
        )



@pytest.mark.parametrize(
    ("market", "line"),
    [
        ("over_1_5", Decimal("2.5")),
        ("over_3_5", Decimal("1.5")),
    ],
)
def test_total_goals_market_id_must_match_catalogue_line(market, line):
    with pytest.raises(ValueError, match="catalogue contract for line"):
        settle_score_based_market(
            quotes(market, ["over", "under"], line=line),
            result(),
        )


def test_rejects_generic_total_goals_market_identifier():
    with pytest.raises(ValueError, match="not a catalogue market ID"):
        settle_score_based_market(
            quotes("over_under_goals", ["over", "under"], line=Decimal("2.5")),
            result(),
        )


def test_full_time_match_result_cannot_be_settled_from_first_half_period():
    with pytest.raises(ValueError, match="requires period=full_time"):
        settle_score_based_market(
            quotes("match_result_1x2", ["home", "draw", "away"], period="first_half"),
            result(),
        )


def test_double_chance_is_restricted_to_full_time_catalogue_contract():
    with pytest.raises(ValueError, match="requires full_time"):
        settle_score_based_market(
            quotes(
                "double_chance",
                ["home_or_draw", "home_or_away", "draw_or_away"],
                period="first_half",
            ),
            result(),
        )

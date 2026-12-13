import pytest

from omegaplus_engine.markets.odds_analysis import (
    bookmaker_fair_probabilities,
    compare_model_to_bookmaker,
)


def test_two_way_odds_remove_overround_and_normalize():
    result = bookmaker_fair_probabilities({"over": 1.8, "under": 2.1})
    assert result["overround"] == pytest.approx(1 / 1.8 + 1 / 2.1 - 1)
    assert sum(result["fair_probabilities"].values()) == pytest.approx(1.0)
    assert result["fair_probabilities"]["over"] > result["fair_probabilities"]["under"]


def test_three_way_market_fair_probabilities_sum_to_one():
    result = bookmaker_fair_probabilities({"home": 2.0, "draw": 3.4, "away": 4.0})
    assert sum(result["fair_probabilities"].values()) == pytest.approx(1.0)
    assert result["outcome_count"] == 3


def test_model_comparison_calculates_edge_and_unit_expected_return():
    result = compare_model_to_bookmaker(
        {"home": 0.55, "draw": 0.25, "away": 0.20},
        {"home": 2.0, "draw": 3.4, "away": 4.0},
    )
    home = result["comparisons"]["home"]
    assert home["probability_edge"] == pytest.approx(0.55 - (0.5 / (0.5 + 1/3.4 + 0.25)))
    assert home["expected_net_return_per_unit"] == pytest.approx(0.10)
    assert result["settlement_scope"] == "standard_win_loss_only"


@pytest.mark.parametrize(
    "odds",
    [
        {"home": 1.0, "away": 2.0},
        {"home": 0, "away": 2.0},
        {"home": float("nan"), "away": 2.0},
        {"home": float("inf"), "away": 2.0},
        {"home": True, "away": 2.0},
        {"home": 2.0},
        {},
    ],
)
def test_rejects_invalid_odds(odds):
    with pytest.raises(ValueError):
        bookmaker_fair_probabilities(odds)


@pytest.mark.parametrize(
    "model",
    [
        {"home": 0.5, "away": 0.4},
        {"home": 1.1, "away": -0.1},
        {"home": float("nan"), "away": 0.0},
        {"home": True, "away": 0.0},
        {"home": 0.5, "draw": 0.2, "away": 0.3},
    ],
)
def test_rejects_invalid_or_mismatched_model_probabilities(model):
    with pytest.raises(ValueError):
        compare_model_to_bookmaker(model, {"home": 2.0, "away": 2.0})


def test_rejects_non_mapping_odds():
    with pytest.raises(ValueError):
        bookmaker_fair_probabilities(None)

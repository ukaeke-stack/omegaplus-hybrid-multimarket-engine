import math

import pytest

from omegaplus_engine.models.multimarket_poisson import poisson_multimarket_probabilities


def test_1x2_probabilities_sum_to_one():
    result = poisson_multimarket_probabilities(1.45, 1.10)["probabilities"]
    assert math.isclose(
        result["home_win"] + result["draw"] + result["away_win"], 1.0, abs_tol=1e-8
    )


def test_double_chance_markets_are_complements_of_losing_outcomes():
    p = poisson_multimarket_probabilities(1.6, 0.9)["probabilities"]
    assert math.isclose(p["double_chance_1x"], p["home_win"] + p["draw"], abs_tol=1e-8)
    assert math.isclose(p["double_chance_12"], p["home_win"] + p["away_win"], abs_tol=1e-8)
    assert math.isclose(p["double_chance_x2"], p["draw"] + p["away_win"], abs_tol=1e-8)


def test_over_under_and_btts_pairs_sum_to_one():
    p = poisson_multimarket_probabilities(1.3, 1.2)["probabilities"]
    for line in ("0_5", "1_5", "2_5", "3_5", "4_5"):
        assert math.isclose(p[f"over_{line}"] + p[f"under_{line}"], 1.0, abs_tol=1e-8)
    for side in ("home", "away"):
        for line in ("0_5", "1_5", "2_5"):
            assert math.isclose(
                p[f"{side}_over_{line}"] + p[f"{side}_under_{line}"], 1.0, abs_tol=1e-8
            )
    assert math.isclose(p["btts_yes"] + p["btts_no"], 1.0, abs_tol=1e-8)


def test_exact_score_ranking_is_sorted_and_limited_to_ten():
    scores = poisson_multimarket_probabilities(1.5, 1.1)["top_correct_scores"]
    assert len(scores) == 10
    assert scores == sorted(scores, key=lambda item: item["probability"], reverse=True)


@pytest.mark.parametrize(("home", "away"), [(0, 1), (-1, 1), (math.inf, 1), (101, 1), (True, 1)])
def test_invalid_expected_goals_rates_are_rejected(home, away):
    with pytest.raises(ValueError):
        poisson_multimarket_probabilities(home, away)

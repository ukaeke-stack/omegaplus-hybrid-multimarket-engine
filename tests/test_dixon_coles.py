import math

import pytest

from omegaplus_engine.models.dixon_coles import dixon_coles_probabilities


def test_zero_rho_reduces_to_independent_poisson():
    from omegaplus_engine.models.multimarket_poisson import poisson_multimarket_probabilities

    dc = dixon_coles_probabilities(1.45, 1.10, rho=0.0)
    independent = poisson_multimarket_probabilities(1.45, 1.10)
    for market in ("home_win", "draw", "away_win", "btts_yes", "over_2_5"):
        assert math.isclose(
            dc["probabilities"][market],
            independent["probabilities"][market],
            abs_tol=2e-8,
        )


def test_market_probabilities_are_coherent():
    p = dixon_coles_probabilities(1.6, 1.0, rho=-0.08)["probabilities"]
    assert math.isclose(p["home_win"] + p["draw"] + p["away_win"], 1.0, abs_tol=1e-8)
    assert math.isclose(p["btts_yes"] + p["btts_no"], 1.0, abs_tol=1e-8)
    for line in ("0_5", "1_5", "2_5", "3_5", "4_5"):
        assert math.isclose(p[f"over_{line}"] + p[f"under_{line}"], 1.0, abs_tol=1e-8)


def test_rho_changes_only_low_score_cells_before_normalization():
    zero = dixon_coles_probabilities(1.4, 1.1, rho=0.0)
    adjusted = dixon_coles_probabilities(1.4, 1.1, rho=-0.1)
    assert zero["top_correct_scores"] != adjusted["top_correct_scores"]
    assert adjusted["rho"] == -0.1


@pytest.mark.parametrize("rho", [float("nan"), float("inf"), True, -1.0])
def test_invalid_or_negative_tau_rho_is_rejected(rho):
    with pytest.raises(ValueError):
        dixon_coles_probabilities(1.4, 1.1, rho=rho)


@pytest.mark.parametrize(("home", "away"), [(0, 1), (-1, 1), (101, 1), (True, 1)])
def test_invalid_rates_are_rejected(home, away):
    with pytest.raises(ValueError):
        dixon_coles_probabilities(home, away)

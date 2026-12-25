import math

import pytest

from omegaplus_engine.models.dixon_coles import dixon_coles_probabilities
from omegaplus_engine.models.poisson import poisson_pmf


def test_zero_rho_reduces_to_independent_poisson():
    home_rate, away_rate = 1.45, 1.10
    result = dixon_coles_probabilities(home_rate, away_rate, rho=0.0)
    home = [poisson_pmf(home_rate, h) for h in range(40)]
    away = [poisson_pmf(away_rate, a) for a in range(40)]
    mass = sum(home) * sum(away)
    expected = {"home_win": 0.0, "draw": 0.0, "away_win": 0.0, "btts_yes": 0.0, "over_2_5": 0.0}
    for h, ph in enumerate(home):
        for a, pa in enumerate(away):
            probability = ph * pa / mass
            if h > a:
                expected["home_win"] += probability
            elif h == a:
                expected["draw"] += probability
            else:
                expected["away_win"] += probability
            if h > 0 and a > 0:
                expected["btts_yes"] += probability
            if h + a > 2:
                expected["over_2_5"] += probability
    for market, value in expected.items():
        assert math.isclose(result["probabilities"][market], value, abs_tol=2e-8)


def test_market_probabilities_are_coherent():
    p = dixon_coles_probabilities(1.6, 1.0, rho=-0.08)["probabilities"]
    assert math.isclose(p["home_win"] + p["draw"] + p["away_win"], 1.0, abs_tol=1e-8)
    assert math.isclose(p["btts_yes"] + p["btts_no"], 1.0, abs_tol=1e-8)
    for line in ("0_5", "1_5", "2_5", "3_5", "4_5"):
        assert math.isclose(p[f"over_{line}"] + p[f"under_{line}"], 1.0, abs_tol=1e-8)


def test_rho_changes_score_distribution():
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

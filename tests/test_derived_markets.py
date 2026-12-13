import pytest

from omegaplus_engine.markets.derived import derive_markets, validate_score_matrix


@pytest.fixture
def matrix():
    return {
        (0, 0): 0.10,
        (1, 0): 0.20,
        (0, 1): 0.15,
        (1, 1): 0.20,
        (2, 1): 0.15,
        (1, 2): 0.10,
        (2, 2): 0.10,
    }


def test_related_markets_are_derived_from_same_joint_distribution(matrix):
    markets = derive_markets(matrix)
    assert markets["match_result_1x2"] == pytest.approx(
        {"home": 0.35, "draw": 0.40, "away": 0.25}
    )
    assert markets["double_chance"] == pytest.approx(
        {"1x": 0.75, "x2": 0.65, "12": 0.60}
    )
    assert markets["btts"] == pytest.approx({"yes": 0.55, "no": 0.45})
    assert markets["goals_totals"]["over_2_5"] == pytest.approx(0.35)
    assert markets["goals_totals"]["under_2_5"] == pytest.approx(0.65)
    assert sum(markets["match_result_1x2"].values()) == pytest.approx(1.0)
    assert sum(markets["correct_score"].values()) == pytest.approx(1.0)


def test_invalid_score_matrix_rejected():
    with pytest.raises(ValueError, match="sum to 1"):
        validate_score_matrix({(0, 0): 0.4, (1, 0): 0.4})


def test_invalid_score_key_rejected():
    with pytest.raises(ValueError, match="Invalid score key"):
        validate_score_matrix({(-1, 0): 1.0})

import pytest
from omegaplus_engine.evaluation.bookmaker_benchmark import evaluate_model_against_bookmaker


def test_scores_model_and_bookmaker_on_identical_outcomes():
    result = evaluate_model_against_bookmaker(
        "match_winner", ["home", "away"],
        [{"home": 0.8, "away": 0.2}, {"home": 0.2, "away": 0.8}],
        [{"home": 2.0, "away": 2.0}, {"home": 2.0, "away": 2.0}],
        labels=["home", "away"],
    )
    assert result["observations"] == 2
    assert result["model_metrics"]["accuracy"] == 1.0
    assert result["model_minus_bookmaker"]["log_loss"] < 0
    assert result["model_minus_bookmaker"]["brier_score"] < 0


def test_rejects_missing_bookmaker_outcome():
    with pytest.raises(ValueError, match="exactly the declared labels"):
        evaluate_model_against_bookmaker(
            "match_winner", ["home"],
            [{"home": 0.5, "draw": 0.3, "away": 0.2}],
            [{"home": 2.0, "draw": 3.0}],
            labels=["home", "draw", "away"],
        )


def test_rejects_unpaired_samples():
    with pytest.raises(ValueError, match="equal length"):
        evaluate_model_against_bookmaker("match_winner", ["home"], [{"home": 1.0}], [],
                                          labels=["home", "away"])


def test_rejects_invalid_model_probability_distribution():
    with pytest.raises(ValueError, match="sum to one"):
        evaluate_model_against_bookmaker(
            "match_winner", ["home"],
            [{"home": 0.6, "draw": 0.3, "away": 0.2}],
            [{"home": 2.0, "draw": 3.0, "away": 4.0}],
            labels=["home", "draw", "away"],
        )


def test_rejects_invalid_odds():
    with pytest.raises(ValueError, match="greater than 1.0"):
        evaluate_model_against_bookmaker(
            "match_winner", ["home"],
            [{"home": 0.5, "draw": 0.3, "away": 0.2}],
            [{"home": 1.0, "draw": 3.0, "away": 4.0}],
            labels=["home", "draw", "away"],
        )

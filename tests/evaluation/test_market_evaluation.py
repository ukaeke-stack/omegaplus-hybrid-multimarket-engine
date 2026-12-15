import pytest

from omegaplus_engine.evaluation.market_evaluation import evaluate_market_forecasts


def test_binary_market_scoring_is_market_scoped_and_deterministic():
    rows = [
        {"match_id": "m1", "outcome": "over", "probabilities": {"over": 0.8, "under": 0.2}},
        {"match_id": "m2", "outcome": "under", "probabilities": {"over": 0.3, "under": 0.7}},
    ]
    first = evaluate_market_forecasts("over_2_5", rows)
    second = evaluate_market_forecasts("over_2_5", rows)
    assert first["market_id"] == "over_2_5"
    assert first["sample_size"] == 2
    assert first["brier_score"] == pytest.approx((0.2 ** 2 + 0.3 ** 2) / 2)
    assert first["log_loss"] == pytest.approx((-__import__("math").log(0.8) - __import__("math").log(0.7)) / 2)
    assert first["markets_pooled"] is False
    assert first["promotion_eligible"] is False
    assert first["evidence_fingerprint"] == second["evidence_fingerprint"]


def test_planned_market_cannot_be_evaluated_as_research():
    with pytest.raises(ValueError, match="not enabled for research evaluation"):
        evaluate_market_forecasts("both_teams_to_score", [])


def test_event_set_market_requires_separate_scoring_contract():
    with pytest.raises(ValueError, match="event_set"):
        evaluate_market_forecasts("correct_score", [])


@pytest.mark.parametrize("probabilities", [
    {"over": 0.8},
    {"over": 0.8, "under": 0.3},
    {"over": float("nan"), "under": 0.0},
    {"over": True, "under": 0.0},
])
def test_rejects_malformed_binary_probability_vectors(probabilities):
    with pytest.raises(ValueError):
        evaluate_market_forecasts("over_2_5", [
            {"match_id": "m1", "outcome": "over", "probabilities": probabilities}
        ])


def test_rejects_duplicate_matches_unknown_outcomes_and_small_samples():
    duplicate = [
        {"match_id": "m1", "outcome": "over", "probabilities": {"over": 0.6, "under": 0.4}},
        {"match_id": "m1", "outcome": "under", "probabilities": {"over": 0.4, "under": 0.6}},
    ]
    with pytest.raises(ValueError, match="duplicate"):
        evaluate_market_forecasts("over_2_5", duplicate)
    with pytest.raises(ValueError, match="outside market"):
        evaluate_market_forecasts("over_2_5", [
            {"match_id": "m2", "outcome": "yes", "probabilities": {"over": 0.6, "under": 0.4}}
        ])
    with pytest.raises(ValueError, match="minimum_sample_size"):
        evaluate_market_forecasts("over_2_5", [], minimum_sample_size=1)

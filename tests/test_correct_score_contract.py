from omegaplus_engine.markets.catalog import get_market


def test_correct_score_catalogue_uses_exact_scorelines_and_exhaustive_other_bucket():
    market = get_market("correct_score")
    assert market.probability_kind == "categorical"
    assert "0-0" in market.outcomes
    assert "4-4" in market.outcomes
    assert market.outcomes[-1] == "other"
    assert len(market.outcomes) == 26

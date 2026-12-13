from datetime import datetime, timedelta, timezone
import math

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.dixon_coles import dixon_coles_probabilities
from omegaplus_engine.models.hybrid import hybrid_multimarket_probabilities, predict_fixture_hybrid


def test_zero_weight_equals_independent_component():
    result = hybrid_multimarket_probabilities(1.4, 1.1, rho=-0.08, dixon_coles_weight=0)
    independent = hybrid_multimarket_probabilities(1.4, 1.1, rho=0, dixon_coles_weight=0)
    assert result["probabilities"] == independent["probabilities"]


def test_full_weight_equals_dixon_coles_component():
    hybrid = hybrid_multimarket_probabilities(1.4, 1.1, rho=-0.08, dixon_coles_weight=1)
    dc_only = dixon_coles_probabilities(1.4, 1.1, rho=-0.08)
    assert hybrid["probabilities"] == dc_only["probabilities"]


def test_blended_market_probability_identities():
    p = hybrid_multimarket_probabilities(1.5, 1.0, rho=-0.08, dixon_coles_weight=0.4)["probabilities"]
    assert math.isclose(p["home_win"] + p["draw"] + p["away_win"], 1.0, abs_tol=2e-8)
    assert math.isclose(p["btts_yes"] + p["btts_no"], 1.0, abs_tol=2e-8)
    assert math.isclose(p["over_2_5"] + p["under_2_5"], 1.0, abs_tol=2e-8)


@pytest.mark.parametrize("weight", [-0.1, 1.1, float("nan"), True])
def test_invalid_blend_weight_rejected(weight):
    with pytest.raises(ValueError):
        hybrid_multimarket_probabilities(1.4, 1.1, dixon_coles_weight=weight)


def test_fixture_fit_uses_only_pre_cutoff_history():
    cutoff = datetime(2025, 1, 10, tzinfo=timezone.utc)
    def record(i, day, home, away, hg, ag):
        kickoff = datetime(2025, 1, day, tzinfo=timezone.utc)
        return MatchRecord(str(i), kickoff, "League", home, away, hg, ag, "test", kickoff + timedelta(hours=3))
    history = [
        record(1, 1, "Alpha", "Beta", 2, 0),
        record(2, 2, "Beta", "Alpha", 1, 1),
        record(3, 3, "Alpha", "Beta", 1, 0),
        record(4, 4, "Beta", "Alpha", 0, 2),
        record(5, 11, "Alpha", "Beta", 8, 8),
    ]
    result = predict_fixture_hybrid(
        history,
        fit_cutoff_utc=cutoff,
        home_team="Alpha",
        away_team="Beta",
        competition="League",
    )
    assert result["fit_metadata"]["training_rows"] == 4
    assert result["fit_metadata"]["fit_cutoff_utc"].endswith("Z")


def test_hybrid_top_scores_use_full_blended_distribution():
    from omegaplus_engine.models.dixon_coles import dixon_coles_scoreline_distribution

    home, away, rho, weight = 1.7, 1.2, -0.12, 0.35
    base = dixon_coles_scoreline_distribution(home, away, rho=0.0)
    adjusted = {item["score"]: item["probability"] for item in
                dixon_coles_scoreline_distribution(home, away, rho=rho)}
    expected = sorted(
        ((item["score"], (1 - weight) * item["probability"] + weight * adjusted[item["score"]])
         for item in base),
        key=lambda item: item[1], reverse=True,
    )[:10]
    actual = hybrid_multimarket_probabilities(
        home, away, rho=rho, dixon_coles_weight=weight
    )["top_correct_scores"]
    assert [item["score"] for item in actual] == [score for score, _ in expected]
    for item, (_, probability) in zip(actual, expected):
        assert math.isclose(item["probability"], probability, abs_tol=1e-10)


def test_hybrid_full_scoreline_distribution_is_normalized():
    from omegaplus_engine.models.dixon_coles import dixon_coles_scoreline_distribution

    scores = dixon_coles_scoreline_distribution(1.6, 1.1, rho=-0.1)
    assert len(scores) > 10
    assert math.isclose(sum(item["probability"] for item in scores), 1.0, abs_tol=1e-12)

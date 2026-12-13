from datetime import datetime, timezone

import pytest

from omegaplus_engine.evaluation.chronological_backtest import (
    forecast_rows_for_model, run_chronological_multimarket_backtest,
)
from omegaplus_engine.evaluation.walk_forward import WalkForwardForecast


def forecast(home, away, probabilities):
    return WalkForwardForecast(
        match_id="fixture-1",
        kickoff_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
        training_rows=40,
        actual_home_goals=home,
        actual_away_goals=away,
        probabilities=probabilities,
    )


def test_convert_1x2_and_over_market_to_settled_rows():
    item = forecast(2, 1, {
        "home_win": .5, "draw": .25, "away_win": .25,
        "over_2_5": .6, "btts_yes": .7,
    })
    rows = forecast_rows_for_model("hybrid", [item], ["1x2", "over_2_5", "btts"])
    assert [(r.market, r.outcome) for r in rows] == [
        ("1x2", "H"), ("over_2_5", "yes"), ("btts", "yes"),
    ]
    assert rows[0].probabilities == {"H": .5, "D": .25, "A": .25}
    assert rows[1].probabilities == {"no": pytest.approx(.4), "yes": .6}


def test_market_outcomes_reflect_score_not_prediction():
    item = forecast(0, 0, {
        "home_win": .4, "draw": .3, "away_win": .3,
        "over_2_5": .7, "btts_yes": .8,
    })
    rows = forecast_rows_for_model("m", [item], ["1x2", "over_2_5", "btts"])
    assert [r.outcome for r in rows] == ["D", "no", "no"]


def test_unknown_market_rejected():
    item = forecast(1, 0, {"home_win": .5})
    with pytest.raises(ValueError, match="unsupported market"):
        forecast_rows_for_model("m", [item], ["correct_score"])


def test_strict_runner_requires_evidence_inputs():
    with pytest.raises(ValueError, match="availability evidence"):
        run_chronological_multimarket_backtest(
            [], [], candidates={"p": {"model_name": "poisson"}},
            markets=["1x2"], availability_ledger=[], result_versions=[],
        )

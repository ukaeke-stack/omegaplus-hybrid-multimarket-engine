import json

import pytest

from omegaplus_engine.evaluation.backtest import (
    ForecastRow, evaluate_comparable_forecasts, read_forecasts,
)


def row(model, match, market, outcome, probs):
    return ForecastRow(model, match, market, outcome, probs)


def test_models_are_scored_on_identical_fixture_intersection():
    rows = (
        row("A", "1", "1x2", "H", {"H": .5, "D": .3, "A": .2}),
        row("A", "2", "1x2", "D", {"H": .2, "D": .5, "A": .3}),
        row("B", "1", "1x2", "H", {"H": .4, "D": .3, "A": .3}),
        row("B", "3", "1x2", "A", {"H": .2, "D": .3, "A": .5}),
    )
    report = evaluate_comparable_forecasts(rows)
    market = report["markets"]["1x2"]
    assert market["common_fixture_count"] == 1
    assert market["models"]["A"]["scored_fixture_count"] == 1
    assert market["models"]["B"]["scored_fixture_count"] == 1
    assert market["model_fixture_counts"] == {"A": 2, "B": 2}


def test_binary_market_uses_positive_class_probability():
    rows = (
        row("A", "1", "over_2_5", "yes", {"no": .2, "yes": .8}),
        row("B", "1", "over_2_5", "yes", {"no": .3, "yes": .7}),
    )
    metrics = evaluate_comparable_forecasts(rows)["markets"]["over_2_5"]["models"]["A"]["metrics"]
    assert metrics["positive_class"] == "yes"
    assert metrics["brier_score"] == pytest.approx(.04)


def test_no_common_fixtures_is_not_scored():
    rows = (
        row("A", "1", "btts", "yes", {"no": .5, "yes": .5}),
        row("B", "2", "btts", "no", {"no": .6, "yes": .4}),
    )
    market = evaluate_comparable_forecasts(rows)["markets"]["btts"]
    assert market["status"] == "not_comparable_no_common_fixtures"


def test_csv_rejects_bad_probability_sum(tmp_path):
    path = tmp_path / "forecasts.csv"
    path.write_text(
        "model,match_id,market,outcome,probabilities_json\n"
        'A,1,1x2,H,"{""H"":0.5,""D"":0.2,""A"":0.2}"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="sum to one"):
        read_forecasts(path)


def test_csv_requires_unique_model_fixture_market(tmp_path):
    path = tmp_path / "forecasts.csv"
    path.write_text(
        "model,match_id,market,outcome,probabilities_json\n"
        'A,1,1x2,H,"{""H"":0.5,""D"":0.3,""A"":0.2}"\n'
        'A,1,1x2,H,"{""H"":0.5,""D"":0.3,""A"":0.2}"\n',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="duplicate"):
        read_forecasts(path)

import pytest

from omegaplus_engine.validation.market_stratified import (
    evaluate_market_by_competition_season,
)


def outcome(match_id, kickoff, result, competition="eng-prem", season="2025-26"):
    return {
        "match_id": match_id,
        "competition_id": competition,
        "season_id": season,
        "kickoff_utc": kickoff,
        "result_available_at_utc": result,
        "outcome": "over",
    }


def forecast(match_id, kickoff, generated, cutoff):
    return {
        "match_id": match_id,
        "kickoff_utc": kickoff,
        "forecast_generated_at_utc": generated,
        "model_fit_cutoff_utc": cutoff,
        "probabilities": {"over": 0.7, "under": 0.3},
    }


def test_reports_each_competition_season_separately_and_marks_small_samples():
    outcomes = [
        outcome("h1", "2025-01-01T12:00:00Z", "2025-01-01T15:00:00Z"),
        outcome("h2", "2025-01-02T12:00:00Z", "2025-01-02T15:00:00Z"),
        outcome("e1", "2025-02-01T12:00:00Z", "2025-02-01T15:00:00Z"),
        outcome("h3", "2024-01-01T12:00:00Z", "2024-01-01T15:00:00Z",
                competition="eng-prem", season="2024-25"),
    ]
    forecasts = [
        forecast("e1", "2025-02-01T12:00:00Z", "2025-02-01T10:00:00Z",
                 "2025-01-31T00:00:00Z")
    ]
    report = evaluate_market_by_competition_season(
        "over_2_5", outcomes, forecasts,
        [{"start_utc": "2025-02-01T00:00:00Z", "end_utc": "2025-03-01T00:00:00Z"}],
        minimum_history=2, minimum_evaluation=1,
    )
    assert report["group_count"] == 2
    assert report["markets_pooled"] is False
    assert report["competitions_pooled"] is False
    current = next(g for g in report["groups"] if g["season_id"] == "2025-26")
    assert current["windows"][0]["historical_baseline_rows"] == 2
    assert current["windows"][0]["scored_forecasts"] == 1
    prior = next(g for g in report["groups"] if g["season_id"] == "2024-25")
    assert prior["windows"][0]["status"] == "insufficient_history"


def test_rejects_missing_grouping_metadata_and_unknown_forecast_ids():
    with pytest.raises(ValueError, match="competition_id"):
        evaluate_market_by_competition_season(
            "over_2_5",
            [{"match_id": "m1", "season_id": "2025-26",
              "kickoff_utc": "2025-01-01T12:00:00Z",
              "result_available_at_utc": "2025-01-01T15:00:00Z",
              "outcome": "over"}],
            [], [{"start_utc": "2025-02-01T00:00:00Z",
                  "end_utc": "2025-03-01T00:00:00Z"}],
        )
    with pytest.raises(ValueError, match="unknown match_ids"):
        evaluate_market_by_competition_season(
            "over_2_5",
            [outcome("m1", "2025-01-01T12:00:00Z", "2025-01-01T15:00:00Z")],
            [forecast("ghost", "2025-01-01T12:00:00Z", "2025-01-01T10:00:00Z",
                      "2024-12-31T00:00:00Z")],
            [{"start_utc": "2025-02-01T00:00:00Z",
              "end_utc": "2025-03-01T00:00:00Z"}],
        )


def test_rejects_duplicate_match_ids_across_strata():
    rows = [
        outcome("same", "2025-01-01T12:00:00Z", "2025-01-01T15:00:00Z"),
        outcome("same", "2025-01-02T12:00:00Z", "2025-01-02T15:00:00Z",
                competition="spa-la-liga"),
    ]
    with pytest.raises(ValueError, match="globally unique"):
        evaluate_market_by_competition_season(
            "over_2_5", rows, [],
            [{"start_utc": "2025-02-01T00:00:00Z",
              "end_utc": "2025-03-01T00:00:00Z"}],
        )

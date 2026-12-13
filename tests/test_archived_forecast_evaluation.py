from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.dixon_coles_rho import HistoricalGoalForecast
from omegaplus_engine.validation.archived_forecast_evaluation import evaluate_archived_scoreline_forecasts

UTC = timezone.utc
BASE = datetime(2025, 1, 1, tzinfo=UTC)


def fixture(mid, day, hg, ag):
    kickoff = BASE + timedelta(days=day)
    return MatchRecord(mid, kickoff, "League", "Home", "Away", hg, ag, "archive",
                       kickoff + timedelta(hours=3))


def forecast(row, home=1.45, away=1.05):
    return HistoricalGoalForecast(
        row.match_id, row.kickoff_utc - timedelta(hours=1),
        row.kickoff_utc - timedelta(days=2), home, away,
        source="test-archive", source_record_id=f"forecast-{row.match_id}",
        archive_retrieved_at_utc=row.kickoff_utc - timedelta(minutes=30),
    )


def data():
    results, forecasts = [], []
    for i in range(80):
        row = fixture(f"cal-{i}", -100 + i, 1 if i % 3 else 0, 1 if i % 4 else 0)
        results.append(row)
        forecasts.append(forecast(row))
    for i in range(12):
        row = fixture(f"test-{i}", 10 + i, 2 if i % 3 else 0, 1 if i % 4 else 2)
        results.append(row)
        forecasts.append(forecast(row, 1.55, 1.1))
    return forecasts, results


def test_evaluates_archived_dixon_coles_forecasts_across_supported_markets():
    forecasts, results = data()
    report = evaluate_archived_scoreline_forecasts(
        forecasts, results,
        calibration_end_utc=BASE,
        test_start_utc=BASE + timedelta(days=10),
        test_end_utc=BASE + timedelta(days=30),
        minimum_rho_history=50,
    )
    assert report["rho"]["training_matches"] == 80
    assert report["test_period"]["scored_fixtures"] == 12
    assert set(report["markets"]) == {
        "match_result_1x2", "correct_score", "over_0_5", "over_1_5",
        "over_2_5", "over_3_5", "over_4_5",
        "under_0_5", "under_1_5", "under_2_5", "under_3_5", "under_4_5",
        "btts_yes", "btts_no",
        "double_chance_home_or_draw", "double_chance_draw_or_away", "double_chance_home_or_away",
        "home_team_over_0_5", "home_team_over_1_5", "home_team_over_2_5",
        "home_team_under_0_5", "home_team_under_1_5", "home_team_under_2_5",
        "away_team_over_0_5", "away_team_over_1_5", "away_team_over_2_5",
        "away_team_under_0_5", "away_team_under_1_5", "away_team_under_2_5",
    }
    assert report["markets"]["match_result_1x2"]["metrics"]["sample_size"] == 12
    assert report["markets"]["correct_score"]["metrics"]["class_count"] == 26
    assert report["markets"]["over_2_5"]["metrics"]["sample_size"] == 12
    assert report["markets"]["under_2_5"]["metrics"]["sample_size"] == 12
    assert report["markets"]["btts_no"]["metrics"]["sample_size"] == 12
    assert report["markets"]["double_chance_home_or_draw"]["metrics"]["sample_size"] == 12
    assert report["markets"]["double_chance_home_or_draw"]["market_lifecycle"] == "planned"
    assert report["markets"]["home_team_under_1_5"]["metrics"]["sample_size"] == 12
    assert report["markets"]["over_2_5"]["market_lifecycle"] == "research"
    assert report["markets"]["over_1_5"]["market_lifecycle"] == "planned"
    assert report["markets"]["correct_score"]["market_lifecycle"] == "planned"
    assert "corners" in report["scope"]["excluded"]


def test_rejects_missing_pair_or_forecast_after_kickoff():
    forecasts, results = data()
    with pytest.raises(ValueError, match="paired record"):
        evaluate_archived_scoreline_forecasts(
            forecasts[:-1], results,
            calibration_end_utc=BASE,
            test_start_utc=BASE + timedelta(days=10),
            test_end_utc=BASE + timedelta(days=30),
        )
    bad = list(forecasts)
    item = bad[-1]
    bad[-1] = HistoricalGoalForecast(
        item.match_id, results[-1].kickoff_utc,
        item.model_fit_cutoff_utc, item.home_expected_goals, item.away_expected_goals,
        source=item.source, source_record_id=item.source_record_id,
        archive_retrieved_at_utc=item.archive_retrieved_at_utc,
    )
    with pytest.raises(ValueError, match="before kickoff"):
        evaluate_archived_scoreline_forecasts(
            bad, results,
            calibration_end_utc=BASE,
            test_start_utc=BASE + timedelta(days=10),
            test_end_utc=BASE + timedelta(days=30),
        )


def test_rejects_non_chronological_periods_and_insufficient_calibration():
    forecasts, results = data()
    with pytest.raises(ValueError, match="calibration_end"):
        evaluate_archived_scoreline_forecasts(
            forecasts, results,
            calibration_end_utc=BASE + timedelta(days=20),
            test_start_utc=BASE + timedelta(days=10),
            test_end_utc=BASE + timedelta(days=30),
        )
    with pytest.raises(ValueError, match="insufficient eligible"):
        evaluate_archived_scoreline_forecasts(
            forecasts, results,
            calibration_end_utc=BASE,
            test_start_utc=BASE + timedelta(days=10),
            test_end_utc=BASE + timedelta(days=30),
            minimum_rho_history=100,
        )


def test_rejects_forecast_archive_retrieved_after_kickoff():
    forecasts, results = data()
    item = forecasts[-1]
    forecasts[-1] = HistoricalGoalForecast(
        item.match_id, item.forecast_generated_at_utc, item.model_fit_cutoff_utc,
        item.home_expected_goals, item.away_expected_goals,
        source=item.source, source_record_id=item.source_record_id,
        archive_retrieved_at_utc=results[-1].kickoff_utc + timedelta(minutes=1),
    )
    with pytest.raises(ValueError, match="archive retrieval"):
        evaluate_archived_scoreline_forecasts(
            forecasts, results,
            calibration_end_utc=BASE,
            test_start_utc=BASE + timedelta(days=10),
            test_end_utc=BASE + timedelta(days=30),
        )

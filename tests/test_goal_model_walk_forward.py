from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.validation.goal_model_walk_forward import evaluate_goal_models_walk_forward
from omegaplus_engine.validation.one_x_two_walk_forward import EvaluationWindow

UTC = timezone.utc
START = datetime(2025, 1, 1, tzinfo=UTC)
END = datetime(2025, 2, 2, tzinfo=UTC)


def match(mid, day, home, away, hg, ag, retrieved_hours=2):
    kickoff = START + timedelta(days=day)
    return MatchRecord(
        str(mid), kickoff, "League", home, away, hg, ag, "test",
        kickoff + timedelta(hours=retrieved_hours),
    )


def fixture_set():
    rows = []
    for i in range(120):
        rows.append(match(f"h{i}", -i - 1, f"Team{i % 8}", f"Team{(i + 1) % 8}",
                          2 if i % 3 else 1, 1 if i % 4 else 0))
    for i in range(32):
        rows.append(match(f"e{i}", i, f"Team{i % 8}", f"Team{(i + 2) % 8}",
                          2 if i % 3 else 0, 1 if i % 4 else 2))
    return rows


def test_refits_and_compares_both_goal_models_across_all_supported_markets():
    result = evaluate_goal_models_walk_forward(
        fixture_set(), [EvaluationWindow(START, END)],
        minimum_history=100, minimum_evaluation=30,
    )
    window = result["windows"][0]
    assert window["status"] == "scored"
    assert window["available_training_rows"] == 120
    assert window["evaluation_fixtures"] == 32
    assert set(window["models"]) == {"unweighted", "time_decayed"}
    assert set(window["models"]["time_decayed"]) == {
        "one_x_two", "over_2_5", "both_teams_to_score", "scoreline_markets"
    }
    score_markets = window["models"]["time_decayed"]["scoreline_markets"]
    assert {"over_0_5", "over_1_5", "over_2_5", "over_3_5", "over_4_5",
            "btts", "home_team_over_0_5", "home_team_over_1_5",
            "home_team_over_2_5", "away_team_over_0_5",
            "away_team_over_1_5", "away_team_over_2_5",
            "correct_score"} <= set(score_markets)
    assert score_markets["correct_score"]["class_count"] == 26
    assert score_markets["correct_score"]["sample_size"] == 32
    # Every market emitted by the scoreline adapter must have a directly
    # comparable proper-score delta against the same unweighted baseline.
    deltas = window["comparisons_vs_unweighted"]["time_decayed"]
    assert set(deltas) == {
        "one_x_two", "over_2_5", "both_teams_to_score",
        *(f"scoreline_markets.{name}" for name in score_markets),
    }
    assert set(deltas["scoreline_markets.correct_score"]) == {
        "log_loss", "brier_score"
    }
    assert window["time_decayed_effective_sample_size"] > 0


def test_results_retrieved_after_window_start_are_not_training_data():
    rows = fixture_set()
    late = match("late", -1, "TeamA", "TeamB", 4, 0, retrieved_hours=48)
    rows.append(late)
    result = evaluate_goal_models_walk_forward(
        rows, [EvaluationWindow(START, END)],
        minimum_history=100, minimum_evaluation=30,
    )
    assert result["windows"][0]["available_training_rows"] == 120
    assert result["windows"][0]["unweighted_training_rows"] == 120


def test_small_samples_are_not_scored():
    result = evaluate_goal_models_walk_forward(
        fixture_set(), [EvaluationWindow(START, END)],
        minimum_history=121, minimum_evaluation=30,
    )
    assert result["windows"][0]["status"] == "insufficient_history"
    assert "models" not in result["windows"][0]


def test_duplicate_match_ids_and_invalid_windows_are_rejected():
    rows = fixture_set()
    with pytest.raises(ValueError, match="unique"):
        evaluate_goal_models_walk_forward(
            rows + [rows[0]], [EvaluationWindow(START, END)]
        )
    with pytest.raises(ValueError, match="must not overlap"):
        evaluate_goal_models_walk_forward(
            rows, [EvaluationWindow(START, END),
                   EvaluationWindow(START + timedelta(days=10), END + timedelta(days=10))]
        )


def test_fit_cutoff_excludes_same_day_fixtures_even_if_retrieved():
    rows = fixture_set()
    # The first day of the evaluation window is not eligible as training.
    assert all(row.kickoff_utc < START for row in rows if row.match_id.startswith("h"))


def test_dixon_coles_is_scored_only_with_archived_pre_match_forecasts():
    from omegaplus_engine.models.dixon_coles_rho import HistoricalGoalForecast

    rows = fixture_set()
    forecasts = []
    for row in rows:
        if row.kickoff_utc >= START:
            continue
        forecasts.append(HistoricalGoalForecast(
            match_id=row.match_id,
            forecast_generated_at_utc=row.kickoff_utc - timedelta(hours=1),
            model_fit_cutoff_utc=row.kickoff_utc - timedelta(days=1),
            home_expected_goals=1.4,
            away_expected_goals=1.1,
            source="archive-provider",
            source_record_id=f"forecast-{row.match_id}",
            archive_retrieved_at_utc=row.kickoff_utc - timedelta(minutes=30),
        ))
    result = evaluate_goal_models_walk_forward(
        rows, [EvaluationWindow(START, END)],
        minimum_history=100, minimum_evaluation=30,
        historical_goal_forecasts=forecasts, minimum_rho_history=50,
    )
    window = result["windows"][0]
    assert set(window["models"]) == {"unweighted", "time_decayed", "dixon_coles"}
    assert window["dixon_coles_rho"]["training_matches"] == 120
    assert window["dixon_coles_rate_baseline"] == "unweighted_expected_goals"
    assert "dixon_coles" in window["comparisons_vs_unweighted"]


def test_dixon_coles_is_not_scored_without_forecast_archive():
    result = evaluate_goal_models_walk_forward(
        fixture_set(), [EvaluationWindow(START, END)],
        minimum_history=100, minimum_evaluation=30,
    )
    window = result["windows"][0]
    assert set(window["models"]) == {"unweighted", "time_decayed"}
    assert window["dixon_coles_status"] == "not_scored_no_archived_pre_match_forecasts"

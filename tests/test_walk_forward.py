from datetime import datetime, timedelta, timezone
import pytest

from omegaplus_engine.validation.walk_forward import (
    EvaluationWindow, HistoricalOver25Outcome, Over25Forecast,
    evaluate_over25_walk_forward,
)

UTC = timezone.utc
START = datetime(2025, 2, 1, tzinfo=UTC)
END = datetime(2025, 4, 1, tzinfo=UTC)


def outcome(mid, kickoff, over, available=None):
    return HistoricalOver25Outcome(
        mid, kickoff, available or kickoff + timedelta(hours=2), over
    )


def forecast(row, probability, fit_cutoff=None, generated=None):
    return Over25Forecast(
        row.match_id, row.kickoff_utc,
        generated or row.kickoff_utc - timedelta(hours=1),
        fit_cutoff or START - timedelta(days=1), probability,
    )


def test_walk_forward_baseline_uses_only_results_available_before_window():
    history = [
        outcome(f"h{i}", START - timedelta(days=10 + i), i % 2 == 0)
        for i in range(120)
    ]
    late = outcome("late-history", START - timedelta(days=1), True,
                   available=START + timedelta(hours=1))
    test_rows = [
        outcome(f"t{i}", START + timedelta(days=i), i % 2 == 0)
        for i in range(30)
    ]
    predictions = [forecast(row, 0.8 if row.over_2_5 else 0.2) for row in test_rows]
    result = evaluate_over25_walk_forward(
        history + [late] + test_rows, predictions,
        [EvaluationWindow(START, END)],
    )
    window = result["windows"][0]
    assert window["historical_baseline_rows"] == 120
    assert window["scored_forecasts"] == 30
    assert window["model_metrics"]["brier_score"] < window["base_rate_metrics"]["brier_score"]


def test_rejects_forecast_generated_after_kickoff():
    row = outcome("m1", START + timedelta(days=1), True)
    bad = forecast(row, 0.7, generated=row.kickoff_utc + timedelta(seconds=1))
    with pytest.raises(ValueError, match="after kickoff"):
        evaluate_over25_walk_forward(
            [row], [bad], [EvaluationWindow(START, END)],
            minimum_history=1, minimum_evaluation=1,
        )


def test_late_model_fit_cutoff_is_not_scored():
    history = [
        outcome(f"h{i}", START - timedelta(days=10 + i), i % 2 == 0)
        for i in range(100)
    ]
    row = outcome("target", START + timedelta(days=1), True)
    bad = forecast(row, 0.7, fit_cutoff=START + timedelta(minutes=1))
    result = evaluate_over25_walk_forward(
        history + [row], [bad], [EvaluationWindow(START, END)],
        minimum_history=100, minimum_evaluation=1,
    )
    assert result["windows"][0]["scored_forecasts"] == 0
    assert result["windows"][0]["forecasts_with_late_fit_cutoff"] == 1
    assert result["windows"][0]["status"] == "insufficient_evaluation_sample"


def test_rejects_outcome_available_before_kickoff():
    row = outcome(
        "impossible-outcome",
        START + timedelta(days=1),
        True,
        available=START,
    )
    with pytest.raises(ValueError, match="available before its kickoff"):
        evaluate_over25_walk_forward(
            [row], [], [EvaluationWindow(START, END)],
            minimum_history=1, minimum_evaluation=1,
        )


def test_rejects_model_fit_cutoff_after_forecast_generation():
    row = outcome("fit-after-forecast", START + timedelta(days=1), True)
    bad = forecast(
        row,
        0.7,
        fit_cutoff=row.kickoff_utc - timedelta(minutes=30),
        generated=row.kickoff_utc - timedelta(hours=1),
    )
    with pytest.raises(ValueError, match="before its declared model-fit cutoff"):
        evaluate_over25_walk_forward(
            [row], [bad], [EvaluationWindow(START, END)],
            minimum_history=1, minimum_evaluation=1,
        )


def test_rejects_overlapping_windows():
    row = outcome("m1", START + timedelta(days=1), True)
    with pytest.raises(ValueError, match="must not overlap"):
        evaluate_over25_walk_forward(
            [row], [], [
                EvaluationWindow(START, END),
                EvaluationWindow(END - timedelta(days=1), END + timedelta(days=1)),
            ],
        )

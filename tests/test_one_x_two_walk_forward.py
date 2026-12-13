from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.validation.one_x_two_walk_forward import (
    EvaluationWindow,
    Historical1X2Outcome,
    OneXTwoForecast,
    evaluate_1x2_walk_forward,
)

UTC = timezone.utc
START = datetime(2025, 2, 1, tzinfo=UTC)
END = datetime(2025, 4, 1, tzinfo=UTC)


def outcome(mid, kickoff, label, available=None):
    return Historical1X2Outcome(
        mid, kickoff, available or kickoff + timedelta(hours=2), label
    )


def forecast(row, probabilities, fit_cutoff=None, generated=None):
    return OneXTwoForecast(
        row.match_id,
        row.kickoff_utc,
        generated or row.kickoff_utc - timedelta(hours=1),
        fit_cutoff or START - timedelta(days=1),
        tuple(probabilities),
    )


def test_1x2_walk_forward_uses_only_pre_window_available_results():
    history = [
        outcome(f"h{i}", START - timedelta(days=10 + i), i % 3)
        for i in range(120)
    ]
    late = outcome(
        "late", START - timedelta(days=1), 0,
        available=START + timedelta(minutes=1),
    )
    test_rows = [
        outcome(f"t{i}", START + timedelta(days=i), i % 3)
        for i in range(30)
    ]
    probabilities = {
        0: (0.8, 0.1, 0.1),
        1: (0.1, 0.8, 0.1),
        2: (0.1, 0.1, 0.8),
    }
    predictions = [forecast(row, probabilities[row.outcome]) for row in test_rows]
    result = evaluate_1x2_walk_forward(
        history + [late] + test_rows,
        predictions,
        [EvaluationWindow(START, END)],
    )
    window = result["windows"][0]
    assert window["historical_baseline_rows"] == 120
    assert window["scored_forecasts"] == 30
    assert window["model_metrics"]["accuracy"] == 1.0
    assert window["model_metrics"]["log_loss"] < window["base_rate_metrics"]["log_loss"]


def test_1x2_late_fit_forecast_is_not_scored():
    history = [outcome(f"h{i}", START - timedelta(days=10 + i), i % 3) for i in range(100)]
    row = outcome("target", START + timedelta(days=1), 0)
    bad = forecast(row, (0.7, 0.2, 0.1), fit_cutoff=START + timedelta(minutes=1))
    result = evaluate_1x2_walk_forward(
        history + [row], [bad], [EvaluationWindow(START, END)],
        minimum_history=100, minimum_evaluation=1,
    )
    window = result["windows"][0]
    assert window["scored_forecasts"] == 0
    assert window["forecasts_with_late_fit_cutoff"] == 1
    assert window["status"] == "insufficient_evaluation_sample"


@pytest.mark.parametrize("probabilities", [
    (0.5, 0.5), (0.2, 0.2, 0.2), (1.1, -0.1, 0.0),
    (float("nan"), 0.5, 0.5),
])
def test_1x2_rejects_invalid_probability_vectors(probabilities):
    row = outcome("m1", START + timedelta(days=1), 0)
    with pytest.raises(ValueError):
        evaluate_1x2_walk_forward(
            [row], [forecast(row, probabilities)], [EvaluationWindow(START, END)],
            minimum_history=1, minimum_evaluation=1,
        )


def test_1x2_rejects_invalid_labels_and_post_kickoff_forecasts():
    row = outcome("m1", START + timedelta(days=1), 3)
    with pytest.raises(ValueError, match="outcome must be"):
        evaluate_1x2_walk_forward(
            [row], [], [EvaluationWindow(START, END)],
            minimum_history=1, minimum_evaluation=1,
        )

    valid = outcome("m2", START + timedelta(days=2), 1)
    bad = forecast(valid, (0.2, 0.6, 0.2), generated=valid.kickoff_utc + timedelta(seconds=1))
    with pytest.raises(ValueError, match="after kickoff"):
        evaluate_1x2_walk_forward(
            [valid], [bad], [EvaluationWindow(START, END)],
            minimum_history=1, minimum_evaluation=1,
        )


def test_1x2_rejects_overlapping_windows():
    row = outcome("m1", START + timedelta(days=1), 0)
    with pytest.raises(ValueError, match="must not overlap"):
        evaluate_1x2_walk_forward(
            [row], [], [
                EvaluationWindow(START, END),
                EvaluationWindow(END - timedelta(days=1), END + timedelta(days=1)),
            ],
        )

def test_1x2_rejects_impossible_result_and_forecast_timestamps():
    kickoff = START + timedelta(days=1)
    impossible = outcome("early-result", kickoff, 1, available=kickoff - timedelta(seconds=1))
    with pytest.raises(ValueError, match="available before kickoff"):
        evaluate_1x2_walk_forward(
            [impossible], [], [EvaluationWindow(START, END)],
            minimum_history=1, minimum_evaluation=1,
        )

    valid = outcome("early-forecast", kickoff, 1)
    bad = forecast(
        valid, (0.2, 0.6, 0.2),
        fit_cutoff=kickoff - timedelta(hours=2),
        generated=kickoff - timedelta(hours=3),
    )
    with pytest.raises(ValueError, match="generated before its model fit cutoff"):
        evaluate_1x2_walk_forward(
            [valid], [bad], [EvaluationWindow(START, END)],
            minimum_history=1, minimum_evaluation=1,
        )

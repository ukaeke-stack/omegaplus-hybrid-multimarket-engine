from datetime import datetime, timedelta, timezone
import pytest

from omegaplus_engine.validation.market_walk_forward import evaluate_market_walk_forward

UTC = timezone.utc
START = datetime(2025, 2, 1, tzinfo=UTC)
END = datetime(2025, 4, 1, tzinfo=UTC)


def stamp(value):
    return value.isoformat()


def outcome(mid, kickoff, value, available=None):
    return {"match_id": mid, "kickoff_utc": stamp(kickoff),
            "result_available_at_utc": stamp(available or kickoff + timedelta(hours=2)),
            "outcome": "over" if value else "under"}


def forecast(row, probability, fit=None, generated=None):
    return {"match_id": row["match_id"], "kickoff_utc": row["kickoff_utc"],
            "forecast_generated_at_utc": stamp(generated or datetime.fromisoformat(row["kickoff_utc"]) - timedelta(hours=1)),
            "model_fit_cutoff_utc": stamp(fit or START - timedelta(days=1)),
            "probabilities": {"over": probability, "under": 1 - probability}}


def test_market_walk_forward_uses_only_prior_available_results_and_calculates_calibration():
    history = [outcome(f"h{i}", START - timedelta(days=10+i), i % 2 == 0) for i in range(120)]
    late = outcome("late", START - timedelta(days=1), True, START + timedelta(hours=1))
    target = [outcome(f"t{i}", START + timedelta(days=i), i % 2 == 0) for i in range(30)]
    predictions = [forecast(row, 0.8 if row["outcome"] == "over" else 0.2) for row in target]
    result = evaluate_market_walk_forward(
        "over_2_5", history + [late] + target, predictions,
        [{"start_utc": stamp(START), "end_utc": stamp(END)}],
    )
    report = result["windows"][0]
    assert report["historical_baseline_rows"] == 120
    assert report["scored_forecasts"] == 30
    assert report["model_metrics"]["brier_score"] < report["historical_frequency_baseline_metrics"]["brier_score"]
    assert "expected_calibration_error" in report["model_metrics"]
    assert result["markets_pooled"] is False
    assert result["promotion_eligible"] is False


def test_rejects_forecast_after_kickoff_and_bad_probability_contract():
    row = outcome("m1", START + timedelta(days=1), True)
    bad = forecast(row, 0.7, generated=START + timedelta(days=2))
    with pytest.raises(ValueError, match="after kickoff"):
        evaluate_market_walk_forward("over_2_5", [row], [bad],
            [{"start_utc": stamp(START), "end_utc": stamp(END)}], minimum_history=1, minimum_evaluation=1)
    bad = forecast(row, 0.7)
    bad["probabilities"] = {"over": 0.7}
    with pytest.raises(ValueError, match="exactly match"):
        evaluate_market_walk_forward("over_2_5", [row], [bad],
            [{"start_utc": stamp(START), "end_utc": stamp(END)}], minimum_history=1, minimum_evaluation=1)


def test_late_fit_cutoff_is_excluded_and_overlapping_windows_rejected():
    history = [outcome(f"h{i}", START - timedelta(days=10+i), i % 2 == 0) for i in range(100)]
    target = outcome("target", START + timedelta(days=1), True)
    late = forecast(target, 0.7, fit=START + timedelta(minutes=1))
    result = evaluate_market_walk_forward("over_2_5", history + [target], [late],
        [{"start_utc": stamp(START), "end_utc": stamp(END)}],
        minimum_history=100, minimum_evaluation=1)
    assert result["windows"][0]["forecasts_with_late_fit_cutoff"] == 1
    assert result["windows"][0]["status"] == "insufficient_evaluation_sample"
    with pytest.raises(ValueError, match="must not overlap"):
        evaluate_market_walk_forward("over_2_5", history + [target], [],
            [{"start_utc": stamp(START), "end_utc": stamp(END)},
             {"start_utc": stamp(END - timedelta(days=1)), "end_utc": stamp(END + timedelta(days=1))}])

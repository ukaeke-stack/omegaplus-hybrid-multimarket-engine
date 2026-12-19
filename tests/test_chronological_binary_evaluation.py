from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.chronological_binary_evaluation import (
    BinaryEvaluationFold,
    evaluate_chronological_binary_market,
)
from omegaplus_engine.strategy.market_metrics import BinaryForecast


BASE = datetime(2026, 1, 1, tzinfo=timezone.utc)


def fold(name, start_day, end_day, cutoff_day):
    return BinaryEvaluationFold(
        name,
        BASE + timedelta(days=cutoff_day),
        BASE + timedelta(days=start_day),
        BASE + timedelta(days=end_day),
    )


def forecast(match, fold_id, kickoff_day, issued_day, probability, outcome):
    return BinaryForecast(
        match, "btts", BASE + timedelta(days=kickoff_day),
        BASE + timedelta(days=issued_day), probability, outcome,
        "model-fingerprint", fold_id,
    )


def valid_rows():
    return [
        forecast("m1", "f1", 11, 7, 0.8, True),
        forecast("m2", "f1", 12, 7, 0.2, False),
        forecast("m3", "f2", 21, 17, 0.7, True),
        forecast("m4", "f2", 22, 17, 0.3, False),
    ]


def valid_folds():
    return [fold("f1", 10, 15, 8), fold("f2", 20, 25, 18)]


def test_evaluates_each_chronological_fold_and_aggregate_without_promotion():
    result = evaluate_chronological_binary_market(
        valid_rows(), valid_folds(), market_id="btts",
        minimum_samples_per_fold=2, minimum_total_samples=4,
    )
    assert result["fold_count"] == 2
    assert [item["fold_id"] for item in result["folds"]] == ["f1", "f2"]
    assert result["aggregate"]["sample_size"] == 4
    assert result["evaluation_status"] == "research_only"
    assert result["promotion_eligible"] is False


def test_rejects_forecast_issued_after_fit_cutoff():
    rows = valid_rows()
    rows[0] = forecast("m1", "f1", 11, 8, 0.8, True)
    with pytest.raises(ValueError, match="strictly before its fold fit cutoff"):
        evaluate_chronological_binary_market(rows, valid_folds(), market_id="btts")


def test_rejects_forecast_outside_assigned_fold_and_duplicate_fixture():
    rows = valid_rows()
    rows[0] = forecast("m1", "f1", 19, 7, 0.8, True)
    with pytest.raises(ValueError, match="inside its assigned evaluation fold"):
        evaluate_chronological_binary_market(rows, valid_folds(), market_id="btts")

    rows = valid_rows()
    rows[1] = forecast("m1", "f1", 12, 7, 0.2, False)
    with pytest.raises(ValueError, match="only once"):
        evaluate_chronological_binary_market(rows, valid_folds(), market_id="btts")


def test_rejects_overlapping_folds_unknown_fold_and_inadequate_fold_sample():
    with pytest.raises(ValueError, match="must not overlap"):
        evaluate_chronological_binary_market(
            valid_rows(), [fold("f1", 10, 21, 8), fold("f2", 20, 25, 18)],
            market_id="btts",
        )
    rows = valid_rows()
    rows[0] = forecast("m1", "unknown", 11, 7, 0.8, True)
    with pytest.raises(ValueError, match="unknown fold_id"):
        evaluate_chronological_binary_market(rows, valid_folds(), market_id="btts")
    with pytest.raises(ValueError, match="fewer than minimum_samples_per_fold"):
        evaluate_chronological_binary_market(
            valid_rows()[:3], valid_folds(), market_id="btts",
            minimum_samples_per_fold=2,
        )


def test_rejects_mixed_model_fingerprints():
    rows = valid_rows()
    rows[-1] = BinaryForecast(
        "m4", "btts", BASE + timedelta(days=22), BASE + timedelta(days=17),
        0.3, False, "different-model", "f2",
    )
    with pytest.raises(ValueError, match="single model fingerprint"):
        evaluate_chronological_binary_market(rows, valid_folds(), market_id="btts")

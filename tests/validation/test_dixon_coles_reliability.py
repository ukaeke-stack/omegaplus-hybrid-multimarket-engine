import pytest

from omegaplus_engine.validation.dixon_coles_reliability import (
    summarize_dixon_coles_reliability,
)


def artifact():
    return {
        "status": "validation_evaluation_only",
        "market_id": "over_2_5",
        "promotion_eligible": False,
        "test_partition_accessed": False,
        "evidence_fingerprint": "sha256:abc",
        "scored_rows": [
            {"match_id": "m1", "candidate_probability": 0.2, "outcome_over_2_5": 0},
            {"match_id": "m2", "candidate_probability": 0.3, "outcome_over_2_5": 1},
            {"match_id": "m3", "candidate_probability": 0.8, "outcome_over_2_5": 1},
            {"match_id": "m4", "candidate_probability": 1.0, "outcome_over_2_5": 1},
        ],
    }


def test_returns_reliability_bins_wilson_intervals_and_descriptive_errors():
    result = summarize_dixon_coles_reliability(artifact(), bin_count=5)
    assert result["sample_size"] == 4
    assert result["market_id"] == "over_2_5"
    assert result["schema"] == "omegaplus-dixon-coles-reliability-v1"
    assert result["promotion_eligible"] is False
    assert result["forecasting_authorized"] is False
    assert result["production_authorized"] is False
    assert result["uncertainty_method"] == "wilson_score_interval_95_percent"
    assert len(result["bins"]) == 2
    final_bin = result["bins"][-1]
    assert final_bin["upper_bound"] == 1.0
    interval = final_bin["observed_frequency_wilson_95"]
    assert 0.0 <= interval["lower"] <= 1.0
    assert 0.0 <= interval["upper"] <= 1.0
    assert interval["lower"] <= final_bin["observed_frequency"] <= interval["upper"]
    assert 0.0 <= result["expected_calibration_error"] <= 1.0
    assert 0.0 <= result["maximum_calibration_error"] <= 1.0


def test_rejects_non_validation_or_wrong_market_artifacts():
    data = artifact()
    data["status"] = "production"
    with pytest.raises(ValueError, match="validation_evaluation_only"):
        summarize_dixon_coles_reliability(data)
    data = artifact()
    data["market_id"] = "btts_yes"
    with pytest.raises(ValueError, match="Over 2.5"):
        summarize_dixon_coles_reliability(data)


def test_rejects_invalid_rows_and_bin_count():
    data = artifact()
    data["scored_rows"][0]["candidate_probability"] = float("nan")
    with pytest.raises(ValueError, match="finite"):
        summarize_dixon_coles_reliability(data)
    with pytest.raises(ValueError, match="between 2 and 50"):
        summarize_dixon_coles_reliability(artifact(), bin_count=1)


def test_rejects_duplicate_ids_and_invalid_boundary_flags():
    data = artifact()
    data["scored_rows"][1]["match_id"] = "m1"
    with pytest.raises(ValueError, match="unique"):
        summarize_dixon_coles_reliability(data)
    data = artifact()
    data["test_partition_accessed"] = True
    with pytest.raises(ValueError, match="boundary flags"):
        summarize_dixon_coles_reliability(data)

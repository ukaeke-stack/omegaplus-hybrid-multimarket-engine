import pytest

from omegaplus_engine.learning.over25_calibration import evaluate_over25_calibration


def rows():
    return [
        {
            "fixture_id": f"fixture-{index:03d}",
            "target_over_2_5": index % 2,
            "probability": 0.8 if index % 2 else 0.2,
        }
        for index in range(120)
    ]


def test_calibration_report_is_deterministic_and_market_scoped():
    first = evaluate_over25_calibration(rows())
    second = evaluate_over25_calibration(rows())
    assert first == second
    assert first["market"] == "over_2_5_total_match_goals"
    assert first["sample_size"] == 120
    assert len(first["reliability_bins"]) == 10
    assert first["expected_calibration_error"] > 0
    assert first["forecasting_authorized"] is False
    assert first["production_authorized"] is False


def test_perfectly_calibrated_two_point_sample_has_zero_ece():
    data = []
    for index in range(200):
        target = index % 2
        data.append({
            "fixture_id": f"balanced-{index}",
            "target_over_2_5": target,
            "probability": 0.5,
        })
    report = evaluate_over25_calibration(data, bin_count=5)
    assert report["expected_calibration_error"] == 0
    assert report["maximum_calibration_error"] == 0
    assert report["brier_score"] == 0.25


def test_input_order_does_not_change_report_fingerprint():
    data = rows()
    first = evaluate_over25_calibration(data)
    second = evaluate_over25_calibration(list(reversed(data)))
    assert first == second


def test_includes_empty_bins_and_wilson_intervals():
    data = rows()
    for row in data:
        row["probability"] = 0.05 if row["target_over_2_5"] == 0 else 0.95
    report = evaluate_over25_calibration(data, bin_count=10)
    assert report["reliability_bins"][4]["count"] == 0
    assert report["reliability_bins"][0]["observed_rate_wilson_95pct"]["lower"] is not None


def test_rejects_duplicate_ids_invalid_probabilities_and_boolean_targets():
    data = rows()
    data[1]["fixture_id"] = data[0]["fixture_id"]
    with pytest.raises(ValueError, match="duplicate fixture_id"):
        evaluate_over25_calibration(data)
    data = rows()
    data[0]["probability"] = float("nan")
    with pytest.raises(ValueError, match="finite probability"):
        evaluate_over25_calibration(data)
    data = rows()
    data[0]["target_over_2_5"] = True
    with pytest.raises(ValueError, match="integer 0 or 1"):
        evaluate_over25_calibration(data)


def test_rejects_single_class_small_sample_and_invalid_bins():
    data = rows()
    for row in data:
        row["target_over_2_5"] = 0
    with pytest.raises(ValueError, match="both target classes"):
        evaluate_over25_calibration(data)
    with pytest.raises(ValueError, match="below minimum_sample_size"):
        evaluate_over25_calibration(rows()[:20])
    with pytest.raises(ValueError, match="bin_count"):
        evaluate_over25_calibration(rows(), bin_count=1)

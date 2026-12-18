import pytest

from omegaplus_engine.learning.over25_calibration_sensitivity import (
    evaluate_over25_calibration_bin_sensitivity,
)


def calibration_rows():
    return [
        {
            "fixture_id": f"fixture-{index:03d}",
            "target_over_2_5": index % 2,
            "probability": (index % 10 + 0.5) / 10,
        }
        for index in range(200)
    ]


def test_reports_bin_count_sensitivity_and_invariant_brier_score():
    report = evaluate_over25_calibration_bin_sensitivity(calibration_rows())
    assert report["market"] == "over_2_5_total_match_goals"
    assert report["sample_size"] == 200
    assert report["bin_counts"] == [5, 10, 15]
    assert len(report["bin_count_results"]) == 3
    assert report["brier_score_bin_invariant"] is True
    assert report["status"] == "diagnostic_only"
    assert report["forecasting_authorized"] is False
    assert report["production_authorized"] is False


def test_report_is_deterministic_and_input_order_invariant():
    rows = calibration_rows()
    first = evaluate_over25_calibration_bin_sensitivity(rows)
    second = evaluate_over25_calibration_bin_sensitivity(list(reversed(rows)))
    assert first == second


@pytest.mark.parametrize("bin_counts", [[10], [5, 5], [1, 10], [5, True], "5,10"])
def test_rejects_invalid_bin_count_configuration(bin_counts):
    with pytest.raises(ValueError):
        evaluate_over25_calibration_bin_sensitivity(
            calibration_rows(), bin_counts=bin_counts
        )


def test_preserves_requested_bin_count_order():
    report = evaluate_over25_calibration_bin_sensitivity(
        calibration_rows(), bin_counts=[15, 5]
    )
    assert report["bin_counts"] == [15, 5]
    assert [item["bin_count"] for item in report["bin_count_results"]] == [15, 5]

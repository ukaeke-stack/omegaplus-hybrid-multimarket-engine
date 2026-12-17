import pytest

from omegaplus_engine.learning.clustered_over25_calibration import (
    evaluate_clustered_over25_calibration,
)


def sample_rows():
    rows = []
    for cluster in range(24):
        for offset in range(6):
            index = cluster * 6 + offset
            target = index % 2
            rows.append({
                "fixture_id": f"fixture-{index:03d}",
                "cluster_id": f"league-season-round-{cluster:02d}",
                "target_over_2_5": target,
                "probability": 0.75 if target else 0.25,
            })
    return rows


def test_cluster_calibration_is_deterministic_and_scoped():
    first = evaluate_clustered_over25_calibration(
        sample_rows(), bootstrap_replicates=1000
    )
    second = evaluate_clustered_over25_calibration(
        sample_rows(), bootstrap_replicates=1000
    )
    assert first == second
    assert first["market"] == "over_2_5_total_match_goals"
    assert first["sample_size"] == 144
    assert first["cluster_count"] == 24
    assert first["resampling_unit"] == "whole_cluster_with_replacement"
    assert set(first["cluster_bootstrap_95pct_intervals"]) == {
        "brier_score", "expected_calibration_error", "maximum_calibration_error"
    }
    assert first["forecasting_authorized"] is False
    assert first["production_authorized"] is False


def test_input_order_does_not_change_report():
    data = sample_rows()
    first = evaluate_clustered_over25_calibration(data, bootstrap_replicates=1000)
    second = evaluate_clustered_over25_calibration(
        list(reversed(data)), bootstrap_replicates=1000
    )
    assert first == second


def test_rejects_duplicate_ids_invalid_targets_and_probabilities():
    data = sample_rows()
    data[1]["fixture_id"] = data[0]["fixture_id"]
    with pytest.raises(ValueError, match="duplicate fixture_id"):
        evaluate_clustered_over25_calibration(data, bootstrap_replicates=1000)
    data = sample_rows()
    data[0]["target_over_2_5"] = True
    with pytest.raises(ValueError, match="integer 0 or 1"):
        evaluate_clustered_over25_calibration(data, bootstrap_replicates=1000)
    data = sample_rows()
    data[0]["probability"] = float("nan")
    with pytest.raises(ValueError, match="finite probability"):
        evaluate_clustered_over25_calibration(data, bootstrap_replicates=1000)


def test_rejects_too_few_clusters_and_invalid_configuration():
    with pytest.raises(ValueError, match="cluster count"):
        evaluate_clustered_over25_calibration(
            sample_rows(), minimum_clusters=25, bootstrap_replicates=1000
        )
    with pytest.raises(ValueError, match="at least 1000"):
        evaluate_clustered_over25_calibration(
            sample_rows(), bootstrap_replicates=100
        )
    with pytest.raises(ValueError, match="bin_count"):
        evaluate_clustered_over25_calibration(sample_rows(), bin_count=1)

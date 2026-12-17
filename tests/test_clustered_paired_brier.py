import pytest

from omegaplus_engine.learning.clustered_paired_brier import (
    evaluate_clustered_paired_brier,
)


def rows():
    result = []
    for cluster in range(24):
        for offset in range(5):
            index = cluster * 5 + offset
            target = index % 2
            result.append({
                "fixture_id": f"fixture-{index:03d}",
                "cluster_id": f"competition-season-round-{cluster:02d}",
                "target_over_2_5": target,
                "baseline_probability": 0.65 if target else 0.35,
                "candidate_probability": 0.85 if target else 0.15,
            })
    return result


def test_cluster_bootstrap_is_deterministic_and_reports_research_only():
    first = evaluate_clustered_paired_brier(rows(), bootstrap_replicates=1000)
    second = evaluate_clustered_paired_brier(rows(), bootstrap_replicates=1000)
    assert first == second
    assert first["sample_size"] == 120
    assert first["cluster_count"] == 24
    assert first["candidate_brier"] < first["baseline_brier"]
    assert first["candidate_brier_improvement"] > 0
    assert first["cluster_bootstrap_95pct_ci"]["lower"] > 0
    assert first["resampling_unit"] == "cluster"
    assert first["cluster_definition_verified"] is False
    assert first["forecasting_authorized"] is False


def test_input_order_does_not_change_fingerprint_or_report():
    data = rows()
    first = evaluate_clustered_paired_brier(data, bootstrap_replicates=1000)
    second = evaluate_clustered_paired_brier(list(reversed(data)), bootstrap_replicates=1000)
    assert first == second


def test_rejects_too_few_clusters_and_single_target_class():
    data = rows()
    with pytest.raises(ValueError, match="cluster count"):
        evaluate_clustered_paired_brier(data, minimum_clusters=25,
                                        bootstrap_replicates=1000)
    for row in data:
        row["target_over_2_5"] = 0
    with pytest.raises(ValueError, match="both target classes"):
        evaluate_clustered_paired_brier(data, bootstrap_replicates=1000)


def test_rejects_duplicate_fixture_ids_and_bad_cluster_ids():
    data = rows()
    data[1]["fixture_id"] = data[0]["fixture_id"]
    with pytest.raises(ValueError, match="duplicate fixture_id"):
        evaluate_clustered_paired_brier(data, bootstrap_replicates=1000)
    data = rows()
    data[0]["cluster_id"] = " "
    with pytest.raises(ValueError, match="cluster_id"):
        evaluate_clustered_paired_brier(data, bootstrap_replicates=1000)


def test_rejects_invalid_probability_and_boolean_target():
    data = rows()
    data[0]["candidate_probability"] = float("inf")
    with pytest.raises(ValueError, match="finite probability"):
        evaluate_clustered_paired_brier(data, bootstrap_replicates=1000)
    data = rows()
    data[0]["target_over_2_5"] = True
    with pytest.raises(ValueError, match="integer 0 or 1"):
        evaluate_clustered_paired_brier(data, bootstrap_replicates=1000)


def test_rejects_invalid_bootstrap_configuration():
    with pytest.raises(ValueError, match="at least 1000"):
        evaluate_clustered_paired_brier(rows(), bootstrap_replicates=100)

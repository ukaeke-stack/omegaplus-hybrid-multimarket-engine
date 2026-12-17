import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.manifest_bound_clustered_subgroup_calibration_uncertainty import (
    evaluate_manifest_bound_over25_clustered_subgroup_calibration_uncertainty,
)


def make_manifest():
    metadata = {
        "dataset_id": "clustered-subgroup-holdout",
        "dataset_role": "holdout",
        "source_name": "synthetic-test-provider",
        "source_reference": "https://example.invalid/results",
        "access_basis": "synthetic test data",
        "label_schema": "over_2_5_total_match_goals_binary_v1",
        "window_start_utc": "2026-01-01T00:00:00Z",
        "window_end_utc": "2026-04-01T00:00:00Z",
        "settlement_cutoff_utc": "2026-04-01T01:00:00Z",
        "created_at_utc": "2026-04-01T02:00:00Z",
    }
    rows = [{
        "fixture_id": f"fixture-{i:03d}",
        "kickoff_at_utc": f"2026-{1 + i // 80:02d}-15T12:00:00Z",
        "settled_at_utc": f"2026-{1 + i // 80:02d}-15T14:00:00Z",
        "target": i % 2,
        "source_reference": "https://example.invalid/match",
    } for i in range(160)]
    return build_dataset_manifest(metadata, rows)


def inputs(manifest):
    predictions, groups, clusters = [], {}, {}
    for i, row in enumerate(manifest["rows"]):
        fixture_id = row["fixture_id"]
        predictions.append({"fixture_id": fixture_id, "probability": 0.4 + (i % 3) * 0.1})
        groups[fixture_id] = "league-a-2025" if i < 80 else "league-b-2025"
        clusters[fixture_id] = f"round-{i % 40:02d}"
    return predictions, groups, clusters


def evaluate(manifest, predictions=None, groups=None, clusters=None, **kwargs):
    p, g, c = inputs(manifest)
    return evaluate_manifest_bound_over25_clustered_subgroup_calibration_uncertainty(
        manifest,
        p if predictions is None else predictions,
        g if groups is None else groups,
        c if clusters is None else clusters,
        minimum_group_size=30,
        minimum_cluster_count=20,
        bootstrap_replicates=200,
        **kwargs,
    )


def test_returns_cluster_bootstrap_intervals_for_each_subgroup():
    manifest = make_manifest()
    report = evaluate(manifest)
    assert len(report["groups"]) == 2
    for group in report["groups"]:
        assert group["status"] == "evaluated"
        assert group["uncertainty"]["method"] == "within_group_whole_cluster_percentile_bootstrap"
        for metric in ("brier_score", "expected_calibration_error", "maximum_calibration_error"):
            interval = group["uncertainty"]["intervals"][metric]
            assert interval["lower_95pct"] <= interval["upper_95pct"]
    assert report["forecasting_authorized"] is False
    assert report["champion_selection_authorized_by_this_report"] is False


def test_retains_small_and_low_cluster_groups_as_not_evaluable():
    manifest = make_manifest()
    predictions, groups, clusters = inputs(manifest)
    for fixture_id in list(groups)[:10]:
        groups[fixture_id] = "tiny-group"
    for fixture_id in list(groups)[80:]:
        clusters[fixture_id] = "one-cluster"
    report = evaluate(manifest, predictions, groups, clusters)
    tiny = next(group for group in report["groups"] if group["competition_season_id"] == "tiny-group")
    assert tiny["reason"] == "below_minimum_group_size"
    low_cluster = next(group for group in report["groups"] if group["competition_season_id"] == "league-b-2025")
    assert low_cluster["reason"] == "below_minimum_cluster_count"


def test_rejects_incomplete_assignment_coverage_and_duplicate_predictions():
    manifest = make_manifest()
    predictions, groups, clusters = inputs(manifest)
    with pytest.raises(ValueError, match="cluster assignments must cover exactly"):
        evaluate(manifest, predictions, groups, dict(list(clusters.items())[:-1]))
    predictions[1]["fixture_id"] = predictions[0]["fixture_id"]
    with pytest.raises(ValueError, match="duplicate prediction"):
        evaluate(manifest, predictions, groups, clusters)


def test_rejects_invalid_probabilities_and_cluster_ids():
    manifest = make_manifest()
    predictions, groups, clusters = inputs(manifest)
    predictions[0]["probability"] = float("nan")
    with pytest.raises(ValueError, match="finite probability"):
        evaluate(manifest, predictions, groups, clusters)
    predictions, groups, clusters = inputs(manifest)
    clusters[next(iter(clusters))] = " "
    with pytest.raises(ValueError, match="cluster assignment"):
        evaluate(manifest, predictions, groups, clusters)


def test_deterministic_under_prediction_ordering():
    manifest = make_manifest()
    predictions, groups, clusters = inputs(manifest)
    first = evaluate(manifest, predictions, groups, clusters)
    second = evaluate(manifest, list(reversed(predictions)), groups, clusters)
    assert first == second


def test_rejects_non_holdout_manifest():
    manifest = make_manifest()
    manifest["metadata"]["dataset_role"] = "train"
    # The manifest fingerprint is now invalid; either invalidity must fail closed.
    predictions, groups, clusters = inputs(make_manifest())
    with pytest.raises(ValueError, match="manifest is invalid"):
        evaluate(manifest, predictions, groups, clusters)

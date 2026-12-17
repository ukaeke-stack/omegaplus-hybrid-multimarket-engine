import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.manifest_bound_clustered_brier_drift import (
    evaluate_manifest_bound_over25_clustered_brier_drift,
)


def make_manifest(dataset_id, start, end, day):
    metadata = {
        "dataset_id": dataset_id, "dataset_role": "holdout",
        "source_name": "synthetic-test-provider",
        "source_reference": "https://example.invalid/results",
        "access_basis": "synthetic test data",
        "label_schema": "over_2_5_total_match_goals_binary_v1",
        "window_start_utc": start, "window_end_utc": end,
        "settlement_cutoff_utc": end.replace("T00:00:00Z", "T01:00:00Z"),
        "created_at_utc": end.replace("T00:00:00Z", "T02:00:00Z"),
    }
    rows = [{
        "fixture_id": f"{dataset_id}-{i:03d}",
        "kickoff_at_utc": f"2026-{day}T12:00:00Z",
        "settled_at_utc": f"2026-{day}T14:00:00Z",
        "target": i % 2, "source_reference": "https://example.invalid/match",
    } for i in range(120)]
    return build_dataset_manifest(metadata, rows)


def predictions(manifest, probability):
    return [{"fixture_id": row["fixture_id"], "probability": probability}
            for row in manifest["rows"]]


def assignments(manifest):
    return {row["fixture_id"]: f"round-{i // 6:02d}"
            for i, row in enumerate(manifest["rows"])}


def run(earlier, later, **kwargs):
    return evaluate_manifest_bound_over25_clustered_brier_drift(
        earlier, predictions(earlier, 0.5), assignments(earlier),
        later, predictions(later, 0.6), assignments(later),
        minimum_sample_size=100, minimum_clusters=20,
        bootstrap_replicates=1000, **kwargs,
    )


def test_clustered_drift_is_deterministic_and_whole_cluster_based():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z",
                            "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z",
                          "2026-03-01T00:00:00Z", "02-15")
    first, second = run(earlier, later), run(earlier, later)
    assert first == second
    assert first["earlier_cluster_count"] == 20
    assert first["later_cluster_count"] == 20
    assert first["whole_cluster_resampling"] is True
    assert first["cluster_assignment_provenance_verified"] is False
    assert first["forecasting_authorized"] is False


def test_rejects_incomplete_cluster_assignment():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z",
                            "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z",
                          "2026-03-01T00:00:00Z", "02-15")
    bad = assignments(earlier)
    bad.pop(next(iter(bad)))
    with pytest.raises(ValueError, match="exactly the manifest fixture IDs"):
        evaluate_manifest_bound_over25_clustered_brier_drift(
            earlier, predictions(earlier, 0.5), bad,
            later, predictions(later, 0.6), assignments(later),
            bootstrap_replicates=1000,
        )


def test_rejects_too_few_clusters():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z",
                            "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z",
                          "2026-03-01T00:00:00Z", "02-15")
    grouped = {row["fixture_id"]: "single-cluster" for row in earlier["rows"]}
    with pytest.raises(ValueError, match="minimum_clusters"):
        evaluate_manifest_bound_over25_clustered_brier_drift(
            earlier, predictions(earlier, 0.5), grouped,
            later, predictions(later, 0.6), assignments(later),
            bootstrap_replicates=1000,
        )

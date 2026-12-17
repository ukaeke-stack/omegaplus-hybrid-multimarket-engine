import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.manifest_bound_calibration_drift_uncertainty import (
    evaluate_manifest_bound_over25_calibration_drift_uncertainty,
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


def predictions(manifest, prefix):
    return [{
        "fixture_id": row["fixture_id"],
        "cluster_id": f"{prefix}-cluster-{i // 3:02d}",
        "probability": 0.35 + (i % 5) * 0.1,
    } for i, row in enumerate(manifest["rows"])]


def evaluate(earlier, later, first=None, second=None, **kwargs):
    return evaluate_manifest_bound_over25_calibration_drift_uncertainty(
        earlier, first if first is not None else predictions(earlier, "early"),
        later, second if second is not None else predictions(later, "late"),
        minimum_clusters=20, bootstrap_replicates=1000, **kwargs,
    )


def test_returns_deterministic_cluster_bootstrap_delta_intervals():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z", "2026-03-01T00:00:00Z", "02-15")
    first, second = predictions(earlier, "early"), predictions(later, "late")
    report = evaluate(earlier, later, first, second)
    repeated = evaluate(earlier, later, list(reversed(first)), list(reversed(second)))
    assert report == repeated
    assert set(report["bootstrap_95pct_intervals_for_deltas"]) == {
        "brier_score", "expected_calibration_error", "maximum_calibration_error"
    }
    assert report["bootstrap_method"] == "independent_whole_cluster_percentile_bootstrap_by_window"
    assert report["cluster_independence_assumed_within_each_window"] is True
    assert report["drift_significance_tested"] is False
    assert report["forecasting_authorized"] is False


def test_rejects_missing_and_extra_predictions():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z", "2026-03-01T00:00:00Z", "02-15")
    with pytest.raises(ValueError, match="complete holdout"):
        evaluate(earlier, later, predictions(earlier, "e")[:-1], predictions(later, "l"))
    extra = predictions(earlier, "e") + [{
        "fixture_id": "unknown", "cluster_id": "x", "probability": 0.5
    }]
    with pytest.raises(ValueError, match="not in the holdout"):
        evaluate(earlier, later, extra, predictions(later, "l"))


def test_rejects_invalid_probability_and_cluster():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z", "2026-03-01T00:00:00Z", "02-15")
    bad = predictions(earlier, "e")
    bad[0]["probability"] = 1.5
    with pytest.raises(ValueError, match="finite probability"):
        evaluate(earlier, later, bad, predictions(later, "l"))
    bad = predictions(earlier, "e")
    bad[0]["cluster_id"] = " "
    with pytest.raises(ValueError, match="cluster_id"):
        evaluate(earlier, later, bad, predictions(later, "l"))


def test_rejects_insufficient_clusters():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z", "2026-03-01T00:00:00Z", "02-15")
    bad = predictions(earlier, "e")
    for row in bad:
        row["cluster_id"] = "one"
    with pytest.raises(ValueError, match="cluster count"):
        evaluate(earlier, later, bad, predictions(later, "l"))


def test_rejects_overlapping_windows():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-01-15T00:00:00Z", "2026-03-01T00:00:00Z", "02-15")
    with pytest.raises(ValueError, match="chronological and non-overlapping"):
        evaluate(earlier, later)


def test_rejects_duplicate_fixture_predictions():
    earlier = make_manifest("early", "2026-01-01T00:00:00Z", "2026-02-01T00:00:00Z", "01-15")
    later = make_manifest("late", "2026-02-01T00:00:00Z", "2026-03-01T00:00:00Z", "02-15")
    bad = predictions(earlier, "e")
    bad[1]["fixture_id"] = bad[0]["fixture_id"]
    with pytest.raises(ValueError, match="duplicate prediction"):
        evaluate(earlier, later, bad, predictions(later, "l"))

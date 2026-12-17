from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.cluster_holdout_evaluation import evaluate_clustered_over25_holdout
import pytest


def manifest(count=120):
    rows = []
    for i in range(count):
        rows.append({
            "fixture_id": f"fx-{i:04d}",
            "kickoff_at_utc": f"2025-01-{1 + i % 28:02d}T12:00:00Z",
            "settled_at_utc": "2025-02-02T00:00:00Z",
            "target": 3 if i % 2 else 2,
            "source_reference": f"source-{i}",
        })
    metadata = {
        "dataset_id": "cluster-holdout", "dataset_role": "holdout",
        "source_name": "provider", "source_reference": "export",
        "access_basis": "contract", "label_schema": "full_time_goals_v1",
        "window_start_utc": "2025-01-01T00:00:00Z",
        "window_end_utc": "2025-02-01T00:00:00Z",
        "settlement_cutoff_utc": "2025-02-03T00:00:00Z",
        "created_at_utc": "2025-02-04T00:00:00Z",
    }
    return build_dataset_manifest(metadata, rows)


def inputs(m):
    predictions, clusters = [], {}
    for i, row in enumerate(m["rows"]):
        positive = row["target"] > 2
        predictions.append({
            "fixture_id": row["fixture_id"],
            "baseline_probability": 0.5,
            "candidate_probability": 0.8 if positive else 0.2,
        })
        clusters[row["fixture_id"]] = f"competition-season-{i // 4:02d}"
    return predictions, clusters


def evaluate(m=None, p=None, c=None, **kwargs):
    m = m or manifest()
    generated_p, generated_c = inputs(m)
    return evaluate_clustered_over25_holdout(
        m, generated_p if p is None else p, generated_c if c is None else c,
        preregistration_fingerprint="a" * 64,
        baseline_model_fingerprint="b" * 64,
        candidate_model_fingerprint="c" * 64,
        bootstrap_iterations=1000, permutation_iterations=1000, **kwargs,
    )


def test_clustered_evaluation_reports_clusters_and_passes_synthetic_case():
    report = evaluate()
    assert report["validation_passed"] is True
    assert report["cluster_count"] == 30
    assert report["cluster_size_min"] == report["cluster_size_max"] == 4
    assert report["cluster_bootstrap_interval_lower"] > 0
    assert report["cluster_sign_flip_p_value_one_sided"] <= 0.05
    assert report["production_authorized"] is False


def test_clustered_result_is_deterministic():
    assert evaluate() == evaluate()


def test_rejects_missing_cluster_assignment():
    m = manifest()
    _, clusters = inputs(m)
    clusters.pop(next(iter(clusters)))
    with pytest.raises(ValueError, match="cluster assignment coverage"):
        evaluate(m, c=clusters)


def test_rejects_too_few_clusters():
    m = manifest()
    p, _ = inputs(m)
    clusters = {row["fixture_id"]: "single-cluster" for row in m["rows"]}
    with pytest.raises(ValueError, match="cluster count"):
        evaluate(m, p=p, c=clusters)


def test_rejects_invalid_cluster_label():
    m = manifest()
    _, clusters = inputs(m)
    clusters[next(iter(clusters))] = ""
    with pytest.raises(ValueError, match="non-empty string"):
        evaluate(m, c=clusters)


def test_rejects_prediction_coverage_mismatch():
    m = manifest()
    p, c = inputs(m)
    with pytest.raises(ValueError, match="prediction fixture coverage"):
        evaluate(m, p=p[:-1], c=c)

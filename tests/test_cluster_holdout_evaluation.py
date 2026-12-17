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


def dependency_fixtures(m):
    return [
        {
            "fixture_id": row["fixture_id"],
            "home_team_id": f"home-{i}",
            "away_team_id": f"away-{i}",
            "competition_season_id": f"season-{i // 4}",
            "time_block_id": f"block-{i // 4}",
        }
        for i, row in enumerate(m["rows"])
    ]


def test_integrated_dependency_components_feed_cluster_evaluator():
    m = manifest()
    p, _ = inputs(m)
    report = evaluate_clustered_over25_holdout(
        m, p, None,
        preregistration_fingerprint="a" * 64,
        baseline_model_fingerprint="b" * 64,
        candidate_model_fingerprint="c" * 64,
        bootstrap_iterations=1000, permutation_iterations=1000,
        dependency_fixtures=dependency_fixtures(m),
    )
    assert report["cluster_count"] == 30
    assert report["dependency_mode"] == "transitive_shared_team_competition_season_time_components"
    assert len(report["dependency_components_fingerprint"]) == 64


def test_integrated_components_reject_giant_dependency_component():
    m = manifest()
    p, _ = inputs(m)
    fixtures = dependency_fixtures(m)
    for row in fixtures:
        row["home_team_id"] = "shared-team"
    with pytest.raises(ValueError, match="cluster count"):
        evaluate_clustered_over25_holdout(
            m, p, None,
            preregistration_fingerprint="a" * 64,
            baseline_model_fingerprint="b" * 64,
            candidate_model_fingerprint="c" * 64,
            bootstrap_iterations=1000, permutation_iterations=1000,
            dependency_fixtures=fixtures,
        )


def test_rejects_both_cluster_sources():
    m = manifest()
    p, c = inputs(m)
    with pytest.raises(ValueError, match="not both"):
        evaluate_clustered_over25_holdout(
            m, p, c,
            preregistration_fingerprint="a" * 64,
            baseline_model_fingerprint="b" * 64,
            candidate_model_fingerprint="c" * 64,
            bootstrap_iterations=1000, permutation_iterations=1000,
            dependency_fixtures=dependency_fixtures(m),
        )


def test_cluster_sign_flip_null_simulation_controls_false_positive_rate():
    import random

    rng = random.Random(32032)
    false_positives = 0
    repetitions = 80
    for trial in range(repetitions):
        m = manifest(160)
        predictions = []
        clusters = {}
        for i, row in enumerate(m["rows"]):
            cluster_index = i // 4
            if i % 4 == 0:
                cluster_sign = rng.choice((-1, 1))
            outcome_positive = row["target"] > 2
            baseline = 0.5
            candidate = (
                0.6 if outcome_positive else 0.4
            ) if cluster_sign > 0 else (
                0.4 if outcome_positive else 0.6
            )
            predictions.append({
                "fixture_id": row["fixture_id"],
                "baseline_probability": baseline,
                "candidate_probability": candidate,
            })
            clusters[row["fixture_id"]] = f"null-cluster-{cluster_index}"
        report = evaluate_clustered_over25_holdout(
            m, predictions, clusters,
            preregistration_fingerprint="d" * 64,
            baseline_model_fingerprint="e" * 64,
            candidate_model_fingerprint="f" * 64,
            bootstrap_iterations=1000,
            permutation_iterations=1000,
        )
        false_positives += int(report["validation_passed"])
    # Broad Monte Carlo tolerance avoids treating a finite simulation as
    # proof of exact nominal calibration. Large inflation still fails.
    assert false_positives / repetitions <= 0.15


def test_unequal_cluster_sizes_are_reported_and_evaluated():
    m = manifest(820)
    predictions = []
    clusters = {}
    cluster_index = 0
    remaining = len(m["rows"])
    sizes = list(range(1, 41))
    for size in sizes:
        for _ in range(size):
            row = m["rows"][len(predictions)]
            positive = row["target"] > 2
            predictions.append({
                "fixture_id": row["fixture_id"],
                "baseline_probability": 0.5,
                "candidate_probability": 0.8 if positive else 0.2,
            })
            clusters[row["fixture_id"]] = f"unequal-{cluster_index}"
        cluster_index += 1
    report = evaluate_clustered_over25_holdout(
        m, predictions, clusters,
        preregistration_fingerprint="d" * 64,
        baseline_model_fingerprint="e" * 64,
        candidate_model_fingerprint="f" * 64,
        bootstrap_iterations=1000,
        permutation_iterations=1000,
    )
    assert report["cluster_count"] == 40
    assert report["cluster_size_min"] == 1
    assert report["cluster_size_max"] == 40
    assert report["paired_sample_size"] == 820


def test_cluster_inference_refuses_below_minimum_independent_units():
    m = manifest(76)
    predictions = []
    clusters = {}
    for i, row in enumerate(m["rows"]):
        positive = row["target"] > 2
        predictions.append({
            "fixture_id": row["fixture_id"],
            "baseline_probability": 0.5,
            "candidate_probability": 0.8 if positive else 0.2,
        })
        clusters[row["fixture_id"]] = f"small-{i // 4}"
    with pytest.raises(ValueError, match="cluster count"):
        evaluate_clustered_over25_holdout(
            m, predictions, clusters,
            preregistration_fingerprint="d" * 64,
            baseline_model_fingerprint="e" * 64,
            candidate_model_fingerprint="f" * 64,
            bootstrap_iterations=1000,
            permutation_iterations=1000,
            minimum_sample_size=1,
        )


def test_rejects_non_integer_full_time_goal_labels():
    from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest

    m = manifest()
    rows = [dict(row) for row in m["rows"]]
    rows[0]["target"] = 2.5
    invalid_manifest = build_dataset_manifest(m["metadata"], rows)
    predictions, clusters = inputs(m)
    with pytest.raises(ValueError, match="finite non-negative total goals"):
        evaluate_clustered_over25_holdout(
            invalid_manifest, predictions, clusters,
            preregistration_fingerprint="d" * 64,
            baseline_model_fingerprint="e" * 64,
            candidate_model_fingerprint="f" * 64,
            bootstrap_iterations=1000,
            permutation_iterations=1000,
        )

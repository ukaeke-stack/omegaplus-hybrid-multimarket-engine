from copy import deepcopy
import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.paired_holdout_evaluation import evaluate_paired_over25_holdout


def holdout_manifest(count=120, role="holdout", label_schema="full_time_goals_v1"):
    start = "2025-01-01T00:00:00Z"
    end = "2025-02-01T00:00:00Z"
    rows = []
    for index in range(count):
        day = 1 + (index % 28)
        rows.append({
            "fixture_id": f"fixture-{index:04d}",
            "kickoff_at_utc": f"2025-01-{day:02d}T12:00:00Z",
            "settled_at_utc": f"2025-02-02T00:00:00Z",
            "target": 3 if index % 2 else 2,
            "source_reference": f"match-source-{index:04d}",
        })
    metadata = {
        "dataset_id": "holdout-2025",
        "dataset_role": role,
        "source_name": "licensed-provider",
        "source_reference": "export-2025",
        "access_basis": "contract-reference",
        "label_schema": label_schema,
        "window_start_utc": start,
        "window_end_utc": end,
        "settlement_cutoff_utc": "2025-02-03T00:00:00Z",
        "created_at_utc": "2025-02-04T00:00:00Z",
    }
    return build_dataset_manifest(metadata, rows)


def predictions(manifest):
    result = []
    for row in manifest["rows"]:
        positive = row["target"] > 2
        result.append({
            "fixture_id": row["fixture_id"],
            "baseline_probability": 0.5,
            "candidate_probability": 0.8 if positive else 0.2,
        })
    return result


def evaluate(manifest=None, rows=None, **kwargs):
    manifest = manifest or holdout_manifest()
    return evaluate_paired_over25_holdout(
        manifest,
        predictions(manifest) if rows is None else rows,
        preregistration_fingerprint="a" * 64,
        baseline_model_fingerprint="b" * 64,
        candidate_model_fingerprint="c" * 64,
        bootstrap_iterations=1000,
        permutation_iterations=1000,
        **kwargs,
    )


def test_computes_paired_brier_improvement_and_passes():
    report = evaluate()
    assert report["validation_passed"] is True
    assert report["metric"] == "brier_score_over_2_5"
    assert report["observed_improvement"] > 0
    assert report["paired_bootstrap_interval_lower"] > 0
    assert report["paired_permutation_p_value_one_sided"] <= 0.05
    assert report["fixture_coverage_exact"] is True
    assert report["champion_selection_authorized"] is False


def test_result_is_deterministic_for_same_evidence():
    assert evaluate() == evaluate()


def test_rejects_missing_fixture_prediction():
    manifest = holdout_manifest()
    rows = predictions(manifest)[:-1]
    with pytest.raises(ValueError, match="coverage mismatch"):
        evaluate(manifest, rows)


def test_rejects_unexpected_fixture_prediction():
    manifest = holdout_manifest()
    rows = predictions(manifest)
    rows[0]["fixture_id"] = "not-in-holdout"
    with pytest.raises(ValueError, match="coverage mismatch"):
        evaluate(manifest, rows)


def test_rejects_duplicate_fixture_predictions():
    manifest = holdout_manifest()
    rows = predictions(manifest)
    rows[-1] = deepcopy(rows[0])
    with pytest.raises(ValueError, match="duplicate prediction"):
        evaluate(manifest, rows)


def test_rejects_probability_outside_unit_interval():
    manifest = holdout_manifest()
    rows = predictions(manifest)
    rows[0]["candidate_probability"] = 1.01
    with pytest.raises(ValueError, match="between zero and one"):
        evaluate(manifest, rows)


def test_rejects_wrong_manifest_role():
    with pytest.raises(ValueError, match="dataset_role=holdout"):
        evaluate(holdout_manifest(role="train"))


def test_rejects_wrong_label_schema():
    with pytest.raises(ValueError, match="label_schema"):
        evaluate(holdout_manifest(label_schema="binary_result_v2"))


def test_rejects_tampered_manifest():
    manifest = holdout_manifest()
    manifest["rows"][0]["target"] = 4
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        evaluate(manifest)


def test_rejects_invalid_goals_target():
    manifest = holdout_manifest()
    manifest["rows"][0]["target"] = "3"
    # Rebuild a valid content fingerprint around a semantically invalid goals label.
    metadata = dict(manifest["metadata"])
    rows = [dict(row) for row in manifest["rows"]]
    rebuilt = build_dataset_manifest(metadata, rows)
    with pytest.raises(ValueError, match="total goals"):
        evaluate(rebuilt)


def test_rejects_same_model_fingerprint():
    manifest = holdout_manifest()
    with pytest.raises(ValueError, match="must differ"):
        evaluate_paired_over25_holdout(
            manifest, predictions(manifest),
            preregistration_fingerprint="a" * 64,
            baseline_model_fingerprint="b" * 64,
            candidate_model_fingerprint="b" * 64,
            bootstrap_iterations=1000, permutation_iterations=1000,
        )


def test_rejects_invalid_iteration_count():
    manifest = holdout_manifest()
    with pytest.raises(ValueError, match="at least 1000"):
        evaluate_paired_over25_holdout(
            manifest, predictions(manifest),
            preregistration_fingerprint="a" * 64,
            baseline_model_fingerprint="b" * 64,
            candidate_model_fingerprint="c" * 64,
            bootstrap_iterations=10, permutation_iterations=1000,
        )

from copy import deepcopy

import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.manifest_bound_paired_brier import (
    evaluate_manifest_bound_paired_brier,
)


def make_manifest(role="holdout"):
    metadata = {
        "dataset_id": "over25-paired-holdout-2026-01",
        "dataset_role": role,
        "source_name": "synthetic-test-provider",
        "source_reference": "https://example.invalid/results",
        "access_basis": "synthetic test data",
        "label_schema": "over_2_5_total_match_goals_binary_v1",
        "window_start_utc": "2026-01-01T00:00:00Z",
        "window_end_utc": "2026-02-01T00:00:00Z",
        "settlement_cutoff_utc": "2026-02-02T00:00:00Z",
        "created_at_utc": "2026-02-03T00:00:00Z",
    }
    rows = [{
        "fixture_id": f"fixture-{i:03d}",
        "kickoff_at_utc": "2026-01-15T15:00:00Z",
        "settled_at_utc": "2026-01-15T17:00:00Z",
        "target": i % 2,
        "source_reference": "https://example.invalid/match",
    } for i in range(120)]
    return build_dataset_manifest(metadata, rows)


def predictions():
    return [{
        "fixture_id": f"fixture-{i:03d}",
        "baseline_probability": 0.5,
        "candidate_probability": 0.8 if i % 2 else 0.2,
    } for i in range(120)]


def evaluate(manifest, rows):
    return evaluate_manifest_bound_paired_brier(
        manifest, rows, minimum_sample_size=100,
        bootstrap_replicates=1000, permutation_replicates=1000,
    )


def test_manifest_bound_paired_brier_is_deterministic_and_bound():
    manifest = make_manifest()
    first = evaluate(manifest, predictions())
    second = evaluate(manifest, list(reversed(predictions())))
    assert first == second
    assert first["holdout_manifest_fingerprint"] == manifest["manifest_fingerprint"]
    assert first["manifest_bound_fixture_coverage"] is True
    assert first["candidate_brier"] < first["baseline_brier"]
    assert first["holdout_custody_verified"] is False
    assert first["forecasting_authorized"] is False
    assert first["production_authorized"] is False


def test_rejects_non_holdout_and_wrong_label_schema():
    with pytest.raises(ValueError, match="requires a holdout"):
        evaluate(make_manifest("train"), predictions())
    manifest = make_manifest()
    metadata = dict(manifest["metadata"])
    metadata["label_schema"] = "another-label"
    rows = [dict(row) for row in manifest["rows"]]
    wrong_schema = build_dataset_manifest(metadata, rows)
    with pytest.raises(ValueError, match="label_schema"):
        evaluate(wrong_schema, predictions())


def test_rejects_tampering_and_non_binary_manifest_targets():
    tampered = deepcopy(make_manifest())
    tampered["rows"][0]["target"] = 1 - tampered["rows"][0]["target"]
    with pytest.raises(ValueError, match="manifest is invalid"):
        evaluate(tampered, predictions())

    manifest = make_manifest()
    rows = [dict(row) for row in manifest["rows"]]
    rows[0]["target"] = True
    rebuilt = build_dataset_manifest(dict(manifest["metadata"]), rows)
    with pytest.raises(ValueError, match="integer 0 or 1"):
        evaluate(rebuilt, predictions())


def test_requires_exact_prediction_fixture_coverage():
    manifest = make_manifest()
    with pytest.raises(ValueError, match="complete holdout"):
        evaluate(manifest, predictions()[:-1])
    extra = predictions() + [{
        "fixture_id": "not-in-holdout",
        "baseline_probability": 0.5,
        "candidate_probability": 0.5,
    }]
    with pytest.raises(ValueError, match="not in the holdout"):
        evaluate(manifest, extra)
    duplicate = predictions() + [predictions()[0]]
    with pytest.raises(ValueError, match="duplicate paired prediction"):
        evaluate(manifest, duplicate)


def test_rejects_malformed_rows_and_bad_probabilities():
    manifest = make_manifest()
    malformed = predictions()
    malformed[0]["unexpected"] = 1
    with pytest.raises(ValueError, match="exact paired schema"):
        evaluate(manifest, malformed)

    invalid = predictions()
    invalid[0]["candidate_probability"] = 1.5
    with pytest.raises(ValueError, match="finite probability"):
        evaluate(manifest, invalid)

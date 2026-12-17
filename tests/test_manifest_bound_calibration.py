from copy import deepcopy

import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.manifest_bound_calibration import (
    evaluate_manifest_bound_over25_calibration,
)


def make_manifest(role="holdout"):
    metadata = {
        "dataset_id": "over25-holdout-2026-01",
        "dataset_role": role,
        "source_name": "test-fixture-provider",
        "source_reference": "https://example.invalid/results",
        "access_basis": "synthetic test data",
        "label_schema": "over_2_5_total_match_goals_binary_v1",
        "window_start_utc": "2026-01-01T00:00:00Z",
        "window_end_utc": "2026-02-01T00:00:00Z",
        "settlement_cutoff_utc": "2026-02-02T00:00:00Z",
        "created_at_utc": "2026-02-03T00:00:00Z",
    }
    rows = []
    for index in range(120):
        rows.append({
            "fixture_id": f"fixture-{index:03d}",
            "kickoff_at_utc": "2026-01-15T15:00:00Z",
            "settled_at_utc": "2026-01-15T17:00:00Z",
            "target": index % 2,
            "source_reference": "https://example.invalid/match",
        })
    return build_dataset_manifest(metadata, rows)


def predictions():
    return [
        {"fixture_id": f"fixture-{index:03d}",
         "probability": 0.8 if index % 2 else 0.2}
        for index in range(120)
    ]


def test_manifest_bound_calibration_is_deterministic_and_fully_bound():
    manifest = make_manifest()
    first = evaluate_manifest_bound_over25_calibration(manifest, predictions())
    second = evaluate_manifest_bound_over25_calibration(manifest, list(reversed(predictions())))
    assert first == second
    assert first["holdout_manifest_fingerprint"] == manifest["manifest_fingerprint"]
    assert first["manifest_bound_fixture_coverage"] is True
    assert first["holdout_custody_verified"] is False
    assert first["forecasting_authorized"] is False


def test_rejects_non_holdout_or_wrong_label_schema():
    with pytest.raises(ValueError, match="requires a holdout"):
        evaluate_manifest_bound_over25_calibration(make_manifest("train"), predictions())
    manifest = make_manifest()
    manifest["metadata"]["label_schema"] = "other-label"
    with pytest.raises(ValueError, match="manifest is invalid"):
        evaluate_manifest_bound_over25_calibration(manifest, predictions())


def test_rejects_missing_extra_and_duplicate_prediction_ids():
    manifest = make_manifest()
    with pytest.raises(ValueError, match="complete holdout"):
        evaluate_manifest_bound_over25_calibration(manifest, predictions()[:-1])
    extra = predictions() + [{"fixture_id": "not-in-holdout", "probability": 0.5}]
    with pytest.raises(ValueError, match="not in the holdout"):
        evaluate_manifest_bound_over25_calibration(manifest, extra)
    duplicate = predictions() + [predictions()[0]]
    with pytest.raises(ValueError, match="duplicate prediction"):
        evaluate_manifest_bound_over25_calibration(manifest, duplicate)


def test_rejects_tampered_manifest_and_invalid_targets():
    manifest = make_manifest()
    tampered = deepcopy(manifest)
    tampered["rows"][0]["target"] = 1 - tampered["rows"][0]["target"]
    with pytest.raises(ValueError, match="manifest is invalid"):
        evaluate_manifest_bound_over25_calibration(tampered, predictions())
    manifest = make_manifest()
    manifest["rows"][0]["target"] = True
    # The fingerprint is intentionally rebuilt around a boolean target, then
    # the adapter must still reject the non-binary integer label type.
    metadata = dict(manifest["metadata"])
    rows = [dict(row) for row in manifest["rows"]]
    rebuilt = build_dataset_manifest(metadata, rows)
    with pytest.raises(ValueError, match="integer 0 or 1"):
        evaluate_manifest_bound_over25_calibration(rebuilt, predictions())

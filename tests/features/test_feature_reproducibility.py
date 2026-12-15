from __future__ import annotations

import copy

import pytest

from omegaplus_engine.features.feature_reproducibility import (
    audit_feature_vector_parity,
    generate_feature_vector,
    validate_feature_manifest,
)


def _manifest():
    return {
        "schema_version": "omegaplus-feature-manifest-v1",
        "required_source_fields": ["home_shots", "away_shots", "home_xg", "away_xg"],
        "features": [
            {"name": "total_shots", "operation": "sum", "inputs": ["home_shots", "away_shots"]},
            {"name": "shot_difference", "operation": "difference", "inputs": ["home_shots", "away_shots"]},
            {"name": "xg_ratio", "operation": "ratio", "inputs": ["home_xg", "away_xg"]},
            {"name": "home_xg_filled", "operation": "identity", "inputs": ["home_xg"],
             "missing_policy": "constant", "fill_value": 0.0},
        ],
    }


def _record():
    return {"home_shots": 12, "away_shots": 8, "home_xg": 1.5, "away_xg": 0.75}


def test_manifest_normalization_and_feature_generation():
    contract = validate_feature_manifest(_manifest())
    assert len(contract["manifest_fingerprint"]) == 64
    assert generate_feature_vector(_manifest(), _record()) == {
        "total_shots": 20.0,
        "shot_difference": 4.0,
        "xg_ratio": 2.0,
        "home_xg_filled": 1.5,
    }


def test_missing_policies_are_explicit_and_deterministic():
    manifest = _manifest()
    record = _record()
    record["home_xg"] = None
    result = generate_feature_vector(manifest, record)
    assert result["home_xg_filled"] == 0.0
    assert result["xg_ratio"] is None


def test_parity_passes_and_detects_mismatch():
    manifest = _manifest()
    record = _record()
    expected = generate_feature_vector(manifest, record)
    passed = audit_feature_vector_parity(manifest, [record], [expected])
    assert passed["passed"] is True
    altered = dict(expected, total_shots=99.0)
    failed = audit_feature_vector_parity(manifest, [record], [altered])
    assert failed["passed"] is False
    assert failed["mismatch_count"] == 1


def test_input_is_not_mutated_and_report_is_deterministic():
    manifest, record = _manifest(), _record()
    before = copy.deepcopy((manifest, record))
    first = audit_feature_vector_parity(manifest, [record], [generate_feature_vector(manifest, record)])
    second = audit_feature_vector_parity(manifest, [record], [generate_feature_vector(manifest, record)])
    assert first["report_fingerprint"] == second["report_fingerprint"]
    assert (manifest, record) == before


def test_rejects_duplicate_names_unsupported_ops_and_missing_fields():
    manifest = _manifest()
    manifest["features"].append(dict(manifest["features"][0]))
    with pytest.raises(ValueError, match="unique"):
        validate_feature_manifest(manifest)
    manifest = _manifest()
    manifest["features"][0]["operation"] = "python_eval"
    with pytest.raises(ValueError, match="unsupported"):
        validate_feature_manifest(manifest)
    with pytest.raises(ValueError, match="missing required source fields"):
        generate_feature_vector(_manifest(), {"home_shots": 2})


def test_rejects_invalid_numbers_and_zero_denominator():
    record = _record()
    record["home_shots"] = float("nan")
    with pytest.raises(ValueError, match="finite numeric"):
        generate_feature_vector(_manifest(), record)
    record = _record()
    record["away_xg"] = 0
    with pytest.raises(ValueError, match="zero denominator"):
        generate_feature_vector(_manifest(), record)


def test_manifest_fingerprint_changes_when_feature_contract_changes():
    first = validate_feature_manifest(_manifest())["manifest_fingerprint"]
    changed = _manifest()
    changed["features"][0]["operation"] = "mean"
    second = validate_feature_manifest(changed)["manifest_fingerprint"]
    assert first != second


def test_parity_rejects_invalid_tolerances_and_vector_shapes():
    with pytest.raises(ValueError, match="absolute_tolerance"):
        audit_feature_vector_parity(_manifest(), [_record()], [{}], absolute_tolerance=-1)
    with pytest.raises(ValueError, match="equal lengths"):
        audit_feature_vector_parity(_manifest(), [_record()], [])

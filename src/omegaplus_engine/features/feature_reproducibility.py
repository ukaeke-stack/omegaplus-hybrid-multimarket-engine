"""Deterministic, declarative feature engineering and parity validation."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import math
from typing import Any


_ALLOWED_OPERATIONS = {"identity", "sum", "mean", "difference", "ratio"}
_ALLOWED_MISSING_POLICIES = {"propagate", "zero", "constant"}


def _canonical_fingerprint(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _numeric(value: object, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be finite numeric data or null")
    return float(value)


def validate_feature_manifest(manifest: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a portable feature contract without evaluating arbitrary code."""
    if not isinstance(manifest, Mapping):
        raise ValueError("manifest must be an object")
    version = manifest.get("schema_version")
    if version != "omegaplus-feature-manifest-v1":
        raise ValueError("unsupported feature manifest schema_version")
    definitions = manifest.get("features")
    if not isinstance(definitions, list) or not definitions:
        raise ValueError("features must be a non-empty list")

    names: set[str] = set()
    normalized = []
    for index, definition in enumerate(definitions):
        prefix = f"features[{index}]"
        if not isinstance(definition, Mapping):
            raise ValueError(f"{prefix} must be an object")
        name, operation, inputs = definition.get("name"), definition.get("operation"), definition.get("inputs")
        if not isinstance(name, str) or not name.strip() or name in names:
            raise ValueError(f"{prefix}.name must be unique and non-empty")
        names.add(name)
        if operation not in _ALLOWED_OPERATIONS:
            raise ValueError(f"{prefix}.operation is unsupported")
        if not isinstance(inputs, list) or not inputs or any(not isinstance(item, str) or not item.strip() for item in inputs):
            raise ValueError(f"{prefix}.inputs must be a non-empty list of field names")
        if operation == "identity" and len(inputs) != 1:
            raise ValueError(f"{prefix}.identity requires exactly one input")
        if operation == "difference" and len(inputs) != 2:
            raise ValueError(f"{prefix}.difference requires exactly two inputs")
        if operation == "ratio" and len(inputs) != 2:
            raise ValueError(f"{prefix}.ratio requires exactly two inputs")
        if operation in {"sum", "mean"} and len(inputs) < 2:
            raise ValueError(f"{prefix}.{operation} requires at least two inputs")
        policy = definition.get("missing_policy", "propagate")
        if policy not in _ALLOWED_MISSING_POLICIES:
            raise ValueError(f"{prefix}.missing_policy is unsupported")
        fill = definition.get("fill_value")
        if policy == "constant":
            fill = _numeric(fill, f"{prefix}.fill_value")
            if fill is None:
                raise ValueError(f"{prefix}.fill_value is required for constant policy")
        elif "fill_value" in definition:
            raise ValueError(f"{prefix}.fill_value is only valid with constant policy")
        normalized.append({
            "name": name, "operation": operation, "inputs": list(inputs),
            "missing_policy": policy, **({"fill_value": fill} if policy == "constant" else {}),
        })

    required = manifest.get("required_source_fields", [])
    if not isinstance(required, list) or any(not isinstance(item, str) or not item.strip() for item in required):
        raise ValueError("required_source_fields must be a list of non-empty strings")
    required_fields = set(required)
    for definition in normalized:
        required_fields.update(definition["inputs"])
    if len(required_fields) != len(set(required)):
        pass
    return {
        "schema_version": version,
        "required_source_fields": sorted(required_fields),
        "features": normalized,
        "manifest_fingerprint": _canonical_fingerprint({
            "schema_version": version,
            "required_source_fields": sorted(required_fields),
            "features": normalized,
        }),
    }


def generate_feature_vector(
    manifest: Mapping[str, Any],
    record: Mapping[str, Any],
) -> dict[str, float | None]:
    """Generate a feature vector using only the validated manifest operations."""
    contract = validate_feature_manifest(manifest)
    if not isinstance(record, Mapping):
        raise ValueError("record must be an object")
    missing_fields = [field for field in contract["required_source_fields"] if field not in record]
    if missing_fields:
        raise ValueError(f"record is missing required source fields: {', '.join(missing_fields)}")

    result: dict[str, float | None] = {}
    for definition in contract["features"]:
        values = [_numeric(record[field], f"record.{field}") for field in definition["inputs"]]
        if any(value is None for value in values):
            policy = definition["missing_policy"]
            if policy == "propagate":
                result[definition["name"]] = None
                continue
            if policy == "zero":
                values = [0.0 if value is None else value for value in values]
            else:
                values = [definition["fill_value"] if value is None else value for value in values]

        numeric_values = [float(value) for value in values]
        operation = definition["operation"]
        if operation == "identity":
            computed = numeric_values[0]
        elif operation == "sum":
            computed = sum(numeric_values)
        elif operation == "mean":
            computed = sum(numeric_values) / len(numeric_values)
        elif operation == "difference":
            computed = numeric_values[0] - numeric_values[1]
        else:
            if numeric_values[1] == 0:
                raise ValueError(f"feature {definition['name']} has a zero denominator")
            computed = numeric_values[0] / numeric_values[1]
        if not math.isfinite(computed):
            raise ValueError(f"feature {definition['name']} produced a non-finite result")
        result[definition["name"]] = computed
    return result


def audit_feature_vector_parity(
    manifest: Mapping[str, Any],
    records: Sequence[Mapping[str, Any]],
    stored_vectors: Sequence[Mapping[str, Any]],
    *,
    absolute_tolerance: float = 1e-9,
    relative_tolerance: float = 1e-7,
) -> dict[str, Any]:
    """Compare manifest-generated values with stored historical/inference vectors."""
    for name, tolerance in (("absolute_tolerance", absolute_tolerance), ("relative_tolerance", relative_tolerance)):
        if isinstance(tolerance, bool) or not isinstance(tolerance, (int, float)) or not math.isfinite(float(tolerance)) or tolerance < 0:
            raise ValueError(f"{name} must be finite and non-negative")
    if not isinstance(records, Sequence) or isinstance(records, (str, bytes)):
        raise ValueError("records must be a sequence")
    if not isinstance(stored_vectors, Sequence) or isinstance(stored_vectors, (str, bytes)):
        raise ValueError("stored_vectors must be a sequence")
    if len(records) != len(stored_vectors):
        raise ValueError("records and stored_vectors must have equal lengths")

    contract = validate_feature_manifest(manifest)
    mismatches = []
    compared = 0
    for row_index, (record, stored) in enumerate(zip(records, stored_vectors)):
        if not isinstance(stored, Mapping):
            raise ValueError(f"stored_vectors[{row_index}] must be an object")
        generated = generate_feature_vector(manifest, record)
        if set(stored) != set(generated):
            mismatches.append({
                "row_index": row_index,
                "feature": "*",
                "reason": "feature_name_set_mismatch",
                "expected_names": sorted(generated),
                "stored_names": sorted(stored),
            })
            continue
        for name, expected in generated.items():
            actual = _numeric(stored[name], f"stored_vectors[{row_index}].{name}")
            compared += 1
            if expected is None or actual is None:
                equal = expected is None and actual is None
            else:
                equal = math.isclose(expected, actual, rel_tol=relative_tolerance, abs_tol=absolute_tolerance)
            if not equal:
                mismatches.append({
                    "row_index": row_index,
                    "feature": name,
                    "reason": "value_mismatch",
                    "generated_value": expected,
                    "stored_value": actual,
                })

    report: dict[str, Any] = {
        "feature_parity_schema": "omegaplus-feature-parity-v1",
        "manifest_fingerprint": contract["manifest_fingerprint"],
        "record_count": len(records),
        "feature_value_comparisons": compared,
        "absolute_tolerance": absolute_tolerance,
        "relative_tolerance": relative_tolerance,
        "mismatch_count": len(mismatches),
        "mismatches": mismatches,
        "passed": not mismatches,
        "assessment_scope": "deterministic_feature_generation_and_vector_parity",
        "data_modified": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
    }
    report["report_fingerprint"] = _canonical_fingerprint(report)
    return report

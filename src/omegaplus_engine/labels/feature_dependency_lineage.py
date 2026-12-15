"""Fail-closed audit of cross-match feature dependency lineage."""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime, timezone
from typing import Any

_SPLIT_ORDER = {"train": 0, "validation": 1, "test": 2}


def _utc(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def audit_feature_dependency_lineage(
    dataset: Mapping[str, Any],
    *,
    match_registry: Mapping[str, Mapping[str, Any]],
) -> dict[str, Any]:
    """Audit explicit feature dependency IDs against event time and split membership.

    match_registry maps every dependency match ID to {kickoff_utc, split}; split
    is train, validation, test, or historical. Unknown IDs fail closed. The
    registry is caller-supplied and is not independently verified.
    """
    if not isinstance(dataset, Mapping):
        raise ValueError("dataset must be a mapping")
    if not isinstance(match_registry, Mapping):
        raise ValueError("match_registry must be a mapping")
    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != set(_SPLIT_ORDER):
        raise ValueError("dataset must contain exactly train, validation, and test splits")

    registry: dict[str, tuple[datetime, str]] = {}
    for match_id, metadata in match_registry.items():
        if not isinstance(match_id, str) or not match_id.strip():
            raise ValueError("match_registry IDs must be non-empty strings")
        if not isinstance(metadata, Mapping):
            raise ValueError(f"match_registry[{match_id}] must be an object")
        kickoff = _utc(metadata.get("kickoff_utc"), f"match_registry[{match_id}].kickoff_utc")
        split = metadata.get("split")
        if split not in (*_SPLIT_ORDER, "historical"):
            raise ValueError(f"match_registry[{match_id}].split is unsupported")
        registry[match_id] = (kickoff, split)

    violations: list[str] = []
    checked = 0
    unresolved: set[str] = set()
    reports: list[dict[str, Any]] = []
    seen_targets: set[str] = set()

    for target_split in ("train", "validation", "test"):
        rows = splits[target_split]
        if not isinstance(rows, list):
            raise ValueError(f"{target_split} must be a list")
        for index, row in enumerate(rows):
            prefix = f"{target_split}[{index}]"
            if not isinstance(row, Mapping):
                raise ValueError(f"{prefix} must be an object")
            target_id = row.get("target_match_id")
            if not isinstance(target_id, str) or not target_id.strip() or target_id in seen_targets:
                raise ValueError(f"{prefix} has a missing or duplicate target_match_id")
            seen_targets.add(target_id)
            cutoff = _utc(row.get("prediction_cutoff_utc"), f"{prefix}.prediction_cutoff_utc")
            features = row.get("features")
            if not isinstance(features, Mapping) or not features:
                raise ValueError(f"{prefix}.features must be a non-empty mapping")

            for feature_name, feature in features.items():
                if not isinstance(feature_name, str) or not feature_name.strip():
                    raise ValueError(f"{prefix} contains an invalid feature name")
                if not isinstance(feature, Mapping):
                    raise ValueError(f"{prefix}.features.{feature_name} must be an object")
                dependencies = feature.get("dependency_match_ids", [])
                if not isinstance(dependencies, list) or any(
                    not isinstance(item, str) or not item.strip() for item in dependencies
                ):
                    raise ValueError(
                        f"{prefix}.features.{feature_name}.dependency_match_ids must be a list of non-empty strings"
                    )
                if len(dependencies) != len(set(dependencies)):
                    raise ValueError(f"{prefix}.features.{feature_name}.dependency_match_ids contains duplicates")

                for dependency_id in dependencies:
                    checked += 1
                    dependency = registry.get(dependency_id)
                    reasons: list[str] = []
                    if dependency is None:
                        unresolved.add(dependency_id)
                        reasons.append("dependency_metadata_unresolved")
                        violations.append(
                            f"feature_dependency_unresolved:{target_split}:{target_id}:{feature_name}:{dependency_id}"
                        )
                    else:
                        dependency_kickoff, dependency_split = dependency
                        if dependency_kickoff > cutoff:
                            reasons.append("dependency_match_after_prediction_cutoff")
                            violations.append(
                                f"feature_dependency_after_cutoff:{target_split}:{target_id}:{feature_name}:{dependency_id}"
                            )
                        if dependency_split != "historical" and _SPLIT_ORDER[dependency_split] > _SPLIT_ORDER[target_split]:
                            reasons.append("dependency_from_later_dataset_split")
                            violations.append(
                                f"feature_dependency_from_later_split:{target_split}:{target_id}:{feature_name}:{dependency_id}"
                            )
                    reports.append({
                        "target_split": target_split,
                        "target_match_id": target_id,
                        "feature_name": feature_name,
                        "dependency_match_id": dependency_id,
                        "dependency_metadata_resolved": dependency is not None,
                        "exclusion_reasons": reasons,
                    })

    return {
        "dependency_lineage_schema": "omegaplus-feature-dependency-lineage-v1",
        "dependency_count": checked,
        "unresolved_dependency_count": len(unresolved),
        "unresolved_dependency_ids": sorted(unresolved),
        "violations": sorted(set(violations)),
        "dependencies": reports,
        "passed": not violations,
        "data_modified": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
        "limitations": [
            "The caller-supplied match registry and dependency IDs are not independently verified.",
            "An unresolved dependency is not assumed safe; it fails the audit.",
            "A passing report covers declared dependencies only and cannot discover hidden feature lineage.",
        ],
    }

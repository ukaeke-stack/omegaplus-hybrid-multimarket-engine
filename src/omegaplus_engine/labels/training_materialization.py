"""Leakage-safe materialization of validated historical research examples.

This boundary joins point-in-time features to independently approved final
labels only after the alignment and schema contracts have passed. It does not
fit, evaluate, serialize model parameters, forecast, or authorize production.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
import hashlib
import json

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.labels.training_alignment import validate_feature_label_alignment
from omegaplus_engine.labels.training_dataset_spec import build_training_dataset_specification

_SPLITS = ("train", "validation", "test")


def _fingerprint(payload: Mapping[str, object]) -> str:
    encoded = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def build_leakage_safe_training_dataset(
    records: Sequence[CanonicalMatchV2],
    *,
    eligibility_manifest: Mapping[str, object],
    partition_manifest: Mapping[str, object],
    partitioned_features: Mapping[str, object],
    label_artifact: Mapping[str, object],
    market_id: str,
) -> dict[str, object]:
    """Materialize one feature/label example per aligned target and split."""
    specification = build_training_dataset_specification(
        records, eligibility_manifest=eligibility_manifest,
        partition_manifest=partition_manifest, partitioned_features=partitioned_features,
        label_artifact=label_artifact, market_id=market_id,
    )
    alignment = validate_feature_label_alignment(
        records, eligibility_manifest=eligibility_manifest,
        partition_manifest=partition_manifest, partitioned_features=partitioned_features,
        label_artifact=label_artifact, market_id=market_id,
    )
    if alignment.get("alignment_complete") is not True:
        raise ValueError("training materialization requires complete feature-label alignment")

    materialized: dict[str, list[dict[str, object]]] = {}
    class_counts: dict[str, dict[str, int]] = {}
    feature_splits = partitioned_features["splits"]
    label_splits = label_artifact["labels_by_split"]

    for split in _SPLITS:
        feature_rows = feature_splits[split]["feature_rows"]
        feature_by_id = {row["target_match_id"]: row for row in feature_rows}
        labels = label_splits[split]
        aligned_ids = alignment["aligned_target_ids_by_split"][split]
        if set(feature_by_id) != set(labels) or set(labels) != set(aligned_ids):
            raise ValueError(f"{split} feature and label targets are not a one-to-one aligned set")

        examples: list[dict[str, object]] = []
        counts = {"under": 0, "over": 0}
        for target_id in aligned_ids:
            feature_row = feature_by_id[target_id]
            label = labels[target_id]
            if label.get("target_match_id") != target_id or label.get("result_status") != "final":
                raise ValueError(f"{split} label for {target_id} is not a confirmed target-matched final result")
            outcome = label.get("outcome")
            if outcome not in {"under", "over"}:
                raise ValueError(f"{split} label for {target_id} has an unsupported outcome")
            encoded_label = 1 if outcome == "over" else 0
            counts[outcome] += 1
            examples.append({
                "target_match_id": target_id,
                "target_kickoff_utc": feature_row["target_kickoff_utc"],
                "competition_id": feature_row["competition_id"],
                "home_team_id": feature_row["home_team_id"],
                "away_team_id": feature_row["away_team_id"],
                "feature_version": feature_row["feature_version"],
                "features": deepcopy(feature_row["features"]),
                "feature_provenance": deepcopy(feature_row["provenance"]),
                "source_match_count": feature_row["source_match_count"],
                "label": encoded_label,
                "label_outcome": outcome,
                "label_provenance": {
                    "available_at_utc": label["available_at_utc"],
                    "availability_evidence_ref": label["availability_evidence_ref"],
                    "source_id": label["label_source_id"],
                    "source_url": label["label_source_url"],
                    "licence_reference": label["label_licence_reference"],
                    "result_status": label["result_status"],
                },
            })
        materialized[split] = examples
        class_counts[split] = counts

    fingerprint_payload = {
        "dataset_schema": "omegaplus-materialized-training-dataset-v1",
        "market_id": market_id,
        "dataset_spec_fingerprint": specification["dataset_spec_fingerprint"],
        "alignment_fingerprint": alignment["alignment_fingerprint"],
        "feature_assembly_fingerprint": alignment["feature_assembly_fingerprint"],
        "label_fingerprint": alignment["label_fingerprint"],
        "partition_fingerprint": alignment["partition_fingerprint"],
        "eligibility_dataset_fingerprint": alignment["eligibility_dataset_fingerprint"],
        "splits": materialized,
        "class_counts": class_counts,
    }
    return {
        **fingerprint_payload,
        "dataset_fingerprint": _fingerprint(fingerprint_payload),
        "example_counts": {split: len(materialized[split]) for split in _SPLITS},
        "class_counts": class_counts,
        "splits": materialized,
        "feature_label_pairs_materialized": True,
        "split_membership_preserved": True,
        "point_in_time_features_preserved": True,
        "missing_values_imputed": False,
        "features_scaled_or_normalized": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
        "limitations": [
            "Materialization is limited to the research-enabled Over 2.5 binary target.",
            "Only complete, independently aligned, final-result-confirmed labels are included.",
            "Point-in-time feature provenance and label provenance are retained separately.",
            "Null feature values are preserved; no imputation, scaling, or normalization is performed.",
            "This artifact does not establish source rights, representativeness, or production readiness.",
            "Model fitting, evaluation, forecasting, and deployment require separate authorization and controls.",
        ],
    }

"""Bind paired Over 2.5 Brier comparison to one verified holdout manifest.

Targets are taken only from the manifest; callers supply paired probabilities.
This adapter establishes content consistency and exact coverage, not source
authenticity, independent custody, or forecasting authorization.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json

from .dataset_provenance import verify_dataset_manifest
from .paired_brier_evaluation import evaluate_paired_brier


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def evaluate_manifest_bound_paired_brier(
    holdout_manifest: Mapping,
    paired_predictions: Sequence[Mapping],
    *,
    minimum_sample_size: int = 100,
    bootstrap_replicates: int = 10000,
    permutation_replicates: int = 20000,
) -> dict:
    """Compare baseline and candidate on exactly the manifest's holdout fixtures."""
    if not isinstance(holdout_manifest, Mapping):
        raise ValueError("holdout dataset manifest is invalid")
    try:
        verify_dataset_manifest(holdout_manifest)
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError("holdout dataset manifest is invalid") from exc

    metadata = holdout_manifest["metadata"]
    if metadata.get("dataset_role") != "holdout":
        raise ValueError("paired evaluation requires a holdout dataset manifest")
    if metadata.get("label_schema") != "over_2_5_total_match_goals_binary_v1":
        raise ValueError("holdout manifest label_schema is not the Over 2.5 binary schema")
    if not isinstance(paired_predictions, Sequence) or isinstance(paired_predictions, (str, bytes)):
        raise ValueError("paired_predictions must be a sequence")

    expected = {}
    for row in holdout_manifest["rows"]:
        target = row["target"]
        if type(target) is not int or target not in (0, 1):
            raise ValueError("holdout targets must be integer 0 or 1 for Over 2.5")
        expected[row["fixture_id"]] = target

    normalized = []
    seen = set()
    for index, raw in enumerate(paired_predictions):
        if not isinstance(raw, Mapping) or set(raw) != {
            "fixture_id", "baseline_probability", "candidate_probability"
        }:
            raise ValueError(f"paired prediction {index} does not match the exact paired schema")
        fixture_id = raw["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"paired_predictions[{index}].fixture_id must be non-empty")
        fixture_id = fixture_id.strip()
        if fixture_id in seen:
            raise ValueError(f"duplicate paired prediction fixture_id: {fixture_id}")
        seen.add(fixture_id)
        if fixture_id not in expected:
            raise ValueError(f"paired prediction fixture {fixture_id} is not in the holdout manifest")
        normalized.append({
            "fixture_id": fixture_id,
            "target_over_2_5": expected[fixture_id],
            "baseline_probability": raw["baseline_probability"],
            "candidate_probability": raw["candidate_probability"],
        })

    if seen != set(expected):
        missing = len(set(expected) - seen)
        raise ValueError(
            "paired predictions do not cover the complete holdout manifest; "
            f"missing={missing}"
        )

    report = evaluate_paired_brier(
        normalized,
        minimum_sample_size=minimum_sample_size,
        bootstrap_replicates=bootstrap_replicates,
        permutation_replicates=permutation_replicates,
    )
    bound = {
        **{key: value for key, value in report.items()
           if key != "report_fingerprint"},
        "holdout_manifest_fingerprint": holdout_manifest["manifest_fingerprint"],
        "holdout_dataset_id": metadata["dataset_id"],
        "holdout_dataset_role": metadata["dataset_role"],
        "manifest_bound_fixture_coverage": True,
        "holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "forecasting_authorized": False,
        "production_authorized": False,
    }
    fingerprint = hashlib.sha256(_canonical(bound).encode("utf-8")).hexdigest()
    return {**bound, "report_fingerprint": fingerprint}

"""Bind Over 2.5 calibration diagnostics to a verified holdout manifest.

The adapter proves content consistency and exact fixture coverage only. It
cannot authenticate the source, prove custody of the holdout, or prove that
the holdout was never used during model development.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json

from .dataset_provenance import verify_dataset_manifest
from .over25_calibration import evaluate_over25_calibration


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def evaluate_manifest_bound_over25_calibration(
    holdout_manifest: Mapping,
    predictions: Sequence[Mapping],
    *,
    minimum_sample_size: int = 100,
    bin_count: int = 10,
) -> dict:
    """Evaluate probabilities only when every prediction binds to holdout rows."""
    if not isinstance(holdout_manifest, Mapping):
        raise ValueError("holdout dataset manifest is invalid")
    try:
        verify_dataset_manifest(holdout_manifest)
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError("holdout dataset manifest is invalid") from exc
    metadata = holdout_manifest["metadata"]
    if metadata.get("dataset_role") != "holdout":
        raise ValueError("calibration evaluation requires a holdout dataset manifest")
    if metadata.get("label_schema") != "over_2_5_total_match_goals_binary_v1":
        raise ValueError("holdout manifest label_schema is not the Over 2.5 binary schema")
    if not isinstance(predictions, Sequence) or isinstance(predictions, (str, bytes)):
        raise ValueError("predictions must be a sequence")

    expected = {}
    for row in holdout_manifest["rows"]:
        target = row["target"]
        if type(target) is not int or target not in (0, 1):
            raise ValueError("holdout targets must be integer 0 or 1 for Over 2.5")
        expected[row["fixture_id"]] = target

    normalized = []
    seen = set()
    for index, raw in enumerate(predictions):
        if not isinstance(raw, Mapping) or set(raw) != {"fixture_id", "probability"}:
            raise ValueError(f"prediction {index} does not match the exact prediction schema")
        fixture_id = raw["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"predictions[{index}].fixture_id must be non-empty")
        fixture_id = fixture_id.strip()
        if fixture_id in seen:
            raise ValueError(f"duplicate prediction fixture_id: {fixture_id}")
        seen.add(fixture_id)
        if fixture_id not in expected:
            raise ValueError(f"prediction fixture {fixture_id} is not in the holdout manifest")
        normalized.append({
            "fixture_id": fixture_id,
            "target_over_2_5": expected[fixture_id],
            "probability": raw["probability"],
        })

    if seen != set(expected):
        missing = sorted(set(expected) - seen)
        raise ValueError(f"predictions do not cover the complete holdout manifest; missing={len(missing)}")

    report = evaluate_over25_calibration(
        normalized,
        minimum_sample_size=minimum_sample_size,
        bin_count=bin_count,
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

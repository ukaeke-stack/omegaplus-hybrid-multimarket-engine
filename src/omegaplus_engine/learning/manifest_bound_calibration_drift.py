"""Compare Over 2.5 calibration across two ordered, manifest-bound holdouts.

The adapter verifies content integrity, chronological non-overlap and exact
fixture coverage. It does not establish independent custody, source
authenticity, statistical significance of drift, or forecasting authority.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import hashlib
import json

from .dataset_provenance import verify_dataset_manifest
from .over25_calibration import evaluate_over25_calibration

_LABEL_SCHEMA = "over_2_5_total_match_goals_binary_v1"


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _calibrate_window(manifest: Mapping, predictions: Sequence[Mapping],
                      *, minimum_sample_size: int, bin_count: int) -> dict:
    if not isinstance(manifest, Mapping):
        raise ValueError("holdout dataset manifest is invalid")
    try:
        verify_dataset_manifest(manifest)
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError("holdout dataset manifest is invalid") from exc

    metadata = manifest["metadata"]
    if metadata.get("dataset_role") != "holdout":
        raise ValueError("calibration drift requires holdout manifests")
    if metadata.get("label_schema") != _LABEL_SCHEMA:
        raise ValueError("holdout manifest label_schema is not the Over 2.5 binary schema")
    if not isinstance(predictions, Sequence) or isinstance(predictions, (str, bytes)):
        raise ValueError("predictions must be a sequence")

    targets = {}
    for row in manifest["rows"]:
        target = row["target"]
        if type(target) is not int or target not in (0, 1):
            raise ValueError("holdout targets must be integer 0 or 1 for Over 2.5")
        targets[row["fixture_id"]] = target

    normalized = []
    seen = set()
    for index, raw in enumerate(predictions):
        if not isinstance(raw, Mapping) or set(raw) != {"fixture_id", "probability"}:
            raise ValueError(f"prediction {index} does not match the exact calibration schema")
        fixture_id = raw["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"predictions[{index}].fixture_id must be non-empty")
        fixture_id = fixture_id.strip()
        if fixture_id in seen:
            raise ValueError(f"duplicate prediction fixture_id: {fixture_id}")
        seen.add(fixture_id)
        if fixture_id not in targets:
            raise ValueError(f"prediction fixture {fixture_id} is not in the holdout manifest")
        normalized.append({
            "fixture_id": fixture_id,
            "target_over_2_5": targets[fixture_id],
            "probability": raw["probability"],
        })

    if seen != set(targets):
        raise ValueError(
            "predictions do not cover the complete holdout manifest; "
            f"missing={len(set(targets) - seen)}"
        )
    report = evaluate_over25_calibration(
        normalized, minimum_sample_size=minimum_sample_size, bin_count=bin_count
    )
    return {
        "dataset_id": metadata["dataset_id"],
        "manifest_fingerprint": manifest["manifest_fingerprint"],
        "window_start_utc": metadata["window_start_utc"],
        "window_end_utc": metadata["window_end_utc"],
        "sample_size": report["sample_size"],
        "positive_rate": report["positive_rate"],
        "brier_score": report["brier_score"],
        "expected_calibration_error": report["expected_calibration_error"],
        "maximum_calibration_error": report["maximum_calibration_error"],
        "calibration_report_fingerprint": report["report_fingerprint"],
        "manifest_bound_fixture_coverage": True,
    }


def evaluate_manifest_bound_over25_calibration_drift(
    earlier_manifest: Mapping,
    earlier_predictions: Sequence[Mapping],
    later_manifest: Mapping,
    later_predictions: Sequence[Mapping],
    *,
    minimum_sample_size: int = 100,
    bin_count: int = 10,
) -> dict:
    """Compare descriptive calibration metrics across ordered non-overlapping holdouts."""
    earlier = _calibrate_window(
        earlier_manifest, earlier_predictions,
        minimum_sample_size=minimum_sample_size, bin_count=bin_count,
    )
    later = _calibrate_window(
        later_manifest, later_predictions,
        minimum_sample_size=minimum_sample_size, bin_count=bin_count,
    )

    earlier_start = _time(earlier["window_start_utc"])
    earlier_end = _time(earlier["window_end_utc"])
    later_start = _time(later["window_start_utc"])
    later_end = _time(later["window_end_utc"])
    if earlier_start >= earlier_end or later_start >= later_end:
        raise ValueError("holdout windows must have positive duration")
    if earlier_end > later_start:
        raise ValueError("holdout windows must be chronological and non-overlapping")
    earlier_ids = {row["fixture_id"] for row in earlier_manifest["rows"]}
    later_ids = {row["fixture_id"] for row in later_manifest["rows"]}
    if earlier_ids & later_ids:
        raise ValueError("holdout manifests must not share fixture IDs")

    metrics = ("positive_rate", "brier_score",
               "expected_calibration_error", "maximum_calibration_error")
    deltas = {
        key: later[key] - earlier[key]
        for key in metrics
    }
    payload = {
        "report_schema": "omegaplus-manifest-bound-calibration-drift-v1",
        "market": "over_2_5_total_match_goals",
        "earlier_window": earlier,
        "later_window": later,
        "later_minus_earlier": deltas,
        "chronological_non_overlapping_windows_verified": True,
        "fixture_id_disjointness_verified": True,
        "drift_significance_tested": False,
        "holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "temporal_generalization_proven": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "research_only": True,
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return {**payload, "report_fingerprint": fingerprint}

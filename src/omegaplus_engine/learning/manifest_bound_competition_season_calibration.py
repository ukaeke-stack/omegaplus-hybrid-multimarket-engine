"""Manifest-bound Over 2.5 calibration diagnostics by competition-season.

Group labels are caller-supplied and must cover every holdout fixture exactly.
Small and single-class groups remain visible but are not scored. This is
descriptive subgroup auditing, not model selection or evidence of transportability.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
import hashlib
import json

from .dataset_provenance import verify_dataset_manifest
from .over25_calibration import evaluate_over25_calibration

_LABEL_SCHEMA = "over_2_5_total_match_goals_binary_v1"


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def evaluate_manifest_bound_over25_competition_season_calibration(
    manifest: Mapping,
    predictions: Sequence[Mapping],
    competition_season_assignments: Mapping[str, str],
    *,
    minimum_group_size: int = 100,
    bin_count: int = 10,
) -> dict:
    """Report Over 2.5 calibration metrics for each competition-season group."""
    if (isinstance(minimum_group_size, bool)
            or not isinstance(minimum_group_size, int)
            or minimum_group_size < 2):
        raise ValueError("minimum_group_size must be an integer of at least two")
    if isinstance(bin_count, bool) or not isinstance(bin_count, int) or not 2 <= bin_count <= 20:
        raise ValueError("bin_count must be an integer from 2 through 20")
    if not isinstance(manifest, Mapping):
        raise ValueError("holdout dataset manifest is invalid")
    try:
        verify_dataset_manifest(manifest)
    except (TypeError, ValueError, KeyError) as exc:
        raise ValueError("holdout dataset manifest is invalid") from exc
    metadata = manifest["metadata"]
    if metadata.get("dataset_role") != "holdout":
        raise ValueError("competition-season calibration requires a holdout manifest")
    if metadata.get("label_schema") != _LABEL_SCHEMA:
        raise ValueError("holdout manifest label_schema is not the Over 2.5 binary schema")
    if not isinstance(competition_season_assignments, Mapping):
        raise ValueError("competition_season_assignments must be a fixture-to-group mapping")
    if not isinstance(predictions, Sequence) or isinstance(predictions, (str, bytes)):
        raise ValueError("predictions must be a sequence")

    targets = {row["fixture_id"]: row["target"] for row in manifest["rows"]}
    fixture_ids = set(targets)
    if set(competition_season_assignments) != fixture_ids:
        raise ValueError("competition-season assignments must cover exactly the manifest fixture IDs")

    grouped: dict[str, list[dict]] = defaultdict(list)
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
        group_id = competition_season_assignments[fixture_id]
        if not isinstance(group_id, str) or not group_id.strip():
            raise ValueError(f"competition-season assignment for {fixture_id} must be non-empty")
        grouped[group_id.strip()].append({
            "fixture_id": fixture_id,
            "target_over_2_5": targets[fixture_id],
            "probability": raw["probability"],
        })
    if seen != fixture_ids:
        raise ValueError(
            "predictions do not cover the complete holdout manifest; "
            f"missing={len(fixture_ids - seen)}"
        )

    reports = []
    for group_id in sorted(grouped):
        rows = sorted(grouped[group_id], key=lambda row: row["fixture_id"])
        positives = sum(row["target_over_2_5"] for row in rows)
        base = {
            "competition_season_id": group_id,
            "sample_size": len(rows),
            "positive_count": positives,
            "negative_count": len(rows) - positives,
        }
        if len(rows) < minimum_group_size:
            reports.append({**base, "status": "not_evaluable",
                            "reason": "below_minimum_group_size", "metrics": None})
        elif positives == 0 or positives == len(rows):
            reports.append({**base, "status": "not_evaluable",
                            "reason": "single_target_class", "metrics": None})
        else:
            calibration = evaluate_over25_calibration(
                rows, minimum_sample_size=minimum_group_size, bin_count=bin_count
            )
            metrics = {
                "positive_rate": calibration["positive_rate"],
                "brier_score": calibration["brier_score"],
                "expected_calibration_error": calibration["expected_calibration_error"],
                "maximum_calibration_error": calibration["maximum_calibration_error"],
                "reliability_bins": calibration["reliability_bins"],
                "grouped_brier_decomposition": calibration["grouped_brier_decomposition"],
                "uncertainty_method": "wilson_95pct_per_reliability_bin",
                "independence_assumed_for_binomial_intervals": True,
            }
            reports.append({**base, "status": "evaluated", "reason": None,
                            "metrics": metrics})

    payload = {
        "report_schema": "omegaplus-manifest-bound-over25-competition-season-calibration-v1",
        "market": "over_2_5_total_match_goals",
        "dataset_id": metadata["dataset_id"],
        "manifest_fingerprint": manifest["manifest_fingerprint"],
        "sample_size": len(targets),
        "competition_season_count": len(grouped),
        "minimum_group_size": minimum_group_size,
        "bin_count": bin_count,
        "groups": reports,
        "group_assignment_coverage_verified": True,
        "group_assignment_provenance_verified": False,
        "multiple_comparison_adjustment_applied": False,
        "subgroup_selection_or_model_tuning_performed": False,
        "holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "transportability_proven": False,
        "champion_selection_authorized_by_this_report": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "research_only": True,
    }
    payload["input_fingerprint"] = hashlib.sha256(_canonical({
        "manifest_fingerprint": manifest["manifest_fingerprint"],
        "predictions": [
            {"fixture_id": row["fixture_id"], "probability": row["probability"]}
            for group_id in sorted(grouped) for row in sorted(grouped[group_id], key=lambda item: item["fixture_id"])
        ],
        "competition_season_assignments": dict(sorted(competition_season_assignments.items())),
        "minimum_group_size": minimum_group_size,
        "bin_count": bin_count,
    }).encode("utf-8")).hexdigest()
    payload["report_fingerprint"] = hashlib.sha256(
        _canonical(payload).encode("utf-8")
    ).hexdigest()
    return payload

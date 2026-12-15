"""Policy-driven readiness assessment for historical research datasets.

This is a pre-modeling evidence report, not a training or production gate.
It combines existing quality and integrity reports with explicit coverage
requirements; it never invents absent country, season, or source-reliability data.
"""
from __future__ import annotations

from collections.abc import Mapping
import hashlib
import json
import math
from typing import Any

_SPLITS = ("train", "validation", "test")
_INTEGER_POLICY = (
    "minimum_examples_per_split",
    "minimum_competitions_per_split",
    "minimum_unique_teams_per_split",
    "minimum_calendar_years_per_split",
    "minimum_distinct_feature_sources_per_split",
)
_RATE_POLICY = ("maximum_unknown_competition_rate", "minimum_feature_provenance_coverage")


def _fingerprint(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _validate_policy(policy: Mapping[str, Any]) -> dict[str, Any]:
    required = set(_INTEGER_POLICY + _RATE_POLICY)
    if not isinstance(policy, Mapping) or set(policy) != required:
        raise ValueError(f"policy must contain exactly: {', '.join(sorted(required))}")
    normalized: dict[str, Any] = {}
    for key in _INTEGER_POLICY:
        value = policy[key]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{key} must be a positive integer")
        normalized[key] = value
    for key in _RATE_POLICY:
        value = policy[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= value <= 1:
            raise ValueError(f"{key} must be a finite number between zero and one")
        normalized[key] = float(value)
    return normalized


def assess_historical_dataset_readiness(
    dataset: Mapping[str, Any],
    *,
    quality_report: Mapping[str, Any],
    integrity_report: Mapping[str, Any],
    policy: Mapping[str, Any],
) -> dict[str, Any]:
    """Assess declared historical-data coverage against explicit requirements."""
    thresholds = _validate_policy(policy)
    dataset_fp = dataset.get("dataset_fingerprint")
    if not isinstance(dataset_fp, str) or not dataset_fp:
        raise ValueError("dataset must have a non-empty dataset_fingerprint")
    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != set(_SPLITS):
        raise ValueError("dataset must contain exactly train, validation, and test splits")

    failures: list[str] = []
    limitations = [
        "Country coverage cannot be assessed because country metadata is absent from the materialized dataset.",
        "Calendar years are used as a proxy; competition-specific season continuity cannot be assessed.",
        "Source reliability, source freshness, and independent source truth are not scored by the current schema.",
        "Coverage checks do not establish licensing validity, representativeness, or predictive usefulness.",
    ]
    for name, report, schema, fingerprint_key in (
        ("quality", quality_report, "omegaplus-training-dataset-quality-v1", "quality_report_fingerprint"),
        ("integrity", integrity_report, "omegaplus-training-dataset-integrity-v1", "integrity_report_fingerprint"),
    ):
        if not isinstance(report, Mapping) or report.get("quality_schema" if name == "quality" else "integrity_schema") != schema:
            failures.append(f"{name}_report_missing_or_wrong_schema")
            continue
        if report.get("dataset_fingerprint") != dataset_fp:
            failures.append(f"{name}_report_dataset_fingerprint_mismatch")
        if report.get("passed") is not True:
            failures.append(f"{name}_report_did_not_pass")
        if not isinstance(report.get(fingerprint_key), str) or not report.get(fingerprint_key):
            failures.append(f"{name}_report_fingerprint_missing")

    quality_splits = quality_report.get("splits", {}) if isinstance(quality_report, Mapping) else {}
    integrity_splits = integrity_report.get("provenance_checks_by_split", {}) if isinstance(integrity_report, Mapping) else {}
    split_report: dict[str, Any] = {}
    for split in _SPLITS:
        rows = splits[split]
        if not isinstance(rows, list) or any(not isinstance(row, Mapping) for row in rows):
            raise ValueError(f"{split} must contain materialized example mappings")
        q = quality_splits.get(split, {}) if isinstance(quality_splits, Mapping) else {}
        p = integrity_splits.get(split, {}) if isinstance(integrity_splits, Mapping) else {}
        count = len(rows)
        competitions = {str(row.get("competition_id") or "unknown") for row in rows}
        unknown_count = sum(1 for row in rows if not row.get("competition_id"))
        teams = {team for row in rows for team in (row.get("home_team_id"), row.get("away_team_id")) if isinstance(team, str) and team}
        years = set(q.get("calendar_year_counts", {}).keys()) if isinstance(q, Mapping) else set()
        source_ids = {
            entry.get("source_id")
            for row in rows
            for family in (row.get("feature_provenance", {}) or {}).values()
            if isinstance(row.get("feature_provenance", {}), Mapping) and isinstance(family, list)
            for entry in family if isinstance(entry, Mapping) and isinstance(entry.get("source_id"), str) and entry.get("source_id")
        }
        source_checks = p.get("feature_sources_checked", 0) if isinstance(p, Mapping) else 0
        provenance_coverage = min(1.0, source_checks / count) if count else 0.0
        unknown_rate = unknown_count / count if count else 1.0
        checks = {
            "example_count": count >= thresholds["minimum_examples_per_split"],
            "competition_count": len(competitions - {"unknown"}) >= thresholds["minimum_competitions_per_split"],
            "unique_team_count": len(teams) >= thresholds["minimum_unique_teams_per_split"],
            "calendar_year_count": len(years) >= thresholds["minimum_calendar_years_per_split"],
            "distinct_feature_sources": len(source_ids) >= thresholds["minimum_distinct_feature_sources_per_split"],
            "unknown_competition_rate": unknown_rate <= thresholds["maximum_unknown_competition_rate"],
            "feature_provenance_coverage": provenance_coverage >= thresholds["minimum_feature_provenance_coverage"],
        }
        for check, passed in checks.items():
            if not passed:
                failures.append(f"{split}:{check}_below_policy")
        split_report[split] = {
            "example_count": count,
            "competition_count": len(competitions - {"unknown"}),
            "unique_team_count": len(teams),
            "calendar_year_count": len(years),
            "distinct_feature_source_count": len(source_ids),
            "unknown_competition_rate": round(unknown_rate, 8),
            "feature_provenance_coverage": round(provenance_coverage, 8),
            "checks": checks,
        }

    payload = {
        "readiness_schema": "omegaplus-historical-dataset-readiness-v1",
        "dataset_fingerprint": dataset_fp,
        "upstream_report_fingerprints": {
            "quality": quality_report.get("quality_report_fingerprint") if isinstance(quality_report, Mapping) else None,
            "integrity": integrity_report.get("integrity_report_fingerprint") if isinstance(integrity_report, Mapping) else None,
        },
        "policy": thresholds,
        "splits": split_report,
        "passed": not failures,
        "failures": sorted(set(failures)),
        "limitations": limitations,
        "country_coverage_assessed": False,
        "competition_season_continuity_assessed": False,
        "source_reliability_assessed": False,
        "source_freshness_assessed": False,
        "data_modified": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
    }
    payload["readiness_report_fingerprint"] = _fingerprint(payload)
    return payload

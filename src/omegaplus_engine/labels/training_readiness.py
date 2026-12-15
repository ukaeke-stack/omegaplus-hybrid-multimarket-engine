"""Fail-closed historical training dataset readiness assessment.

This is a research-data gate only. It does not authorize model training,
evaluation, forecasting, or deployment.
"""
from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime
import hashlib
import json
import math
from typing import Any


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed


def _fingerprint(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def assess_historical_dataset_readiness(
    dataset: Mapping[str, Any],
    *,
    assessed_at_utc: str,
    minimum_coverage_ratio: float = 0.80,
    minimum_source_reliability: float = 0.80,
    maximum_source_age_days: int = 90,
    minimum_label_completeness: float = 0.98,
) -> dict[str, Any]:
    """Assess coverage, source quality/freshness and final-label completeness.

    Expected dataset keys:
      splits: train/validation/test materialized rows (as in TRAINING-04)
      competition_coverage: [{competition_id, season, expected_match_count,
                              observed_match_count}]
      source_registry: [{source_id, reliability_score, last_verified_at_utc}]
    """
    assessed_at = _timestamp(assessed_at_utc, "assessed_at_utc")
    for name, value in (
        ("minimum_coverage_ratio", minimum_coverage_ratio),
        ("minimum_source_reliability", minimum_source_reliability),
        ("minimum_label_completeness", minimum_label_completeness),
    ):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError(f"{name} must be a number between zero and one")
        if not math.isfinite(float(value)) or not 0 <= value <= 1:
            raise ValueError(f"{name} must be a number between zero and one")
    if isinstance(maximum_source_age_days, bool) or not isinstance(maximum_source_age_days, int) or maximum_source_age_days < 0:
        raise ValueError("maximum_source_age_days must be a non-negative integer")

    violations: list[str] = []
    coverage = dataset.get("competition_coverage")
    if not isinstance(coverage, list) or not coverage:
        raise ValueError("competition_coverage must be a non-empty list")
    coverage_rows = []
    seen_competitions: set[tuple[str, str]] = set()
    for index, item in enumerate(coverage):
        if not isinstance(item, Mapping):
            raise ValueError(f"competition_coverage[{index}] must be an object")
        competition, season = item.get("competition_id"), item.get("season")
        if not isinstance(competition, str) or not competition.strip() or not isinstance(season, str) or not season.strip():
            raise ValueError(f"competition_coverage[{index}] requires competition_id and season")
        key = (competition, season)
        if key in seen_competitions:
            raise ValueError(f"duplicate competition-season coverage entry: {competition}:{season}")
        seen_competitions.add(key)
        expected, observed = item.get("expected_match_count"), item.get("observed_match_count")
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 0 for v in (expected, observed)):
            raise ValueError(f"competition_coverage[{index}] counts must be non-negative integers")
        if expected == 0 or observed > expected:
            violations.append(f"invalid_coverage_counts:{competition}:{season}")
            ratio = 0.0
        else:
            ratio = observed / expected
            if ratio < minimum_coverage_ratio:
                violations.append(f"coverage_below_threshold:{competition}:{season}")
        coverage_rows.append({
            "competition_id": competition, "season": season,
            "expected_match_count": expected, "observed_match_count": observed,
            "coverage_ratio": round(ratio, 8),
        })

    registry = dataset.get("source_registry")
    if not isinstance(registry, list) or not registry:
        raise ValueError("source_registry must be a non-empty list")
    source_ids: set[str] = set()
    source_rows = []
    for index, source in enumerate(registry):
        if not isinstance(source, Mapping):
            raise ValueError(f"source_registry[{index}] must be an object")
        source_id = source.get("source_id")
        if not isinstance(source_id, str) or not source_id.strip() or source_id in source_ids:
            raise ValueError(f"source_registry[{index}] has a missing or duplicate source_id")
        source_ids.add(source_id)
        score = source.get("reliability_score")
        if isinstance(score, bool) or not isinstance(score, (int, float)) or not math.isfinite(float(score)) or not 0 <= score <= 1:
            raise ValueError(f"source {source_id} reliability_score must be between zero and one")
        verified = _timestamp(source.get("last_verified_at_utc"), f"source {source_id}.last_verified_at_utc")
        age_days = (assessed_at - verified).total_seconds() / 86400
        if age_days < 0:
            violations.append(f"source_verification_in_future:{source_id}")
        if age_days > maximum_source_age_days:
            violations.append(f"source_verification_stale:{source_id}")
        if score < minimum_source_reliability:
            violations.append(f"source_reliability_below_threshold:{source_id}")
        source_rows.append({
            "source_id": source_id, "reliability_score": float(score),
            "verification_age_days": round(age_days, 4),
        })

    splits = dataset.get("splits")
    if not isinstance(splits, Mapping) or set(splits) != {"train", "validation", "test"}:
        raise ValueError("dataset must contain exactly train, validation, and test splits")
    total_rows = labelled_rows = provenance_complete_rows = 0
    referenced_sources: set[str] = set()
    for split in ("train", "validation", "test"):
        rows = splits[split]
        if not isinstance(rows, list):
            raise ValueError(f"{split} must be a list")
        for index, row in enumerate(rows):
            if not isinstance(row, Mapping):
                raise ValueError(f"{split}[{index}] must be an object")
            total_rows += 1
            if row.get("label") in (0, 1) and isinstance(row.get("label_provenance"), Mapping) and row["label_provenance"].get("result_status") == "final":
                labelled_rows += 1
                provenance = row["label_provenance"]
                sid = provenance.get("source_id")
                if isinstance(sid, str) and sid in source_ids and all(
                    isinstance(provenance.get(field), str) and provenance[field].strip()
                    for field in ("source_url", "licence_reference", "availability_evidence_ref")
                ):
                    provenance_complete_rows += 1
                    referenced_sources.add(sid)
                else:
                    violations.append(f"incomplete_or_unregistered_label_source:{split}:{index}")
            else:
                violations.append(f"label_missing_or_not_final:{split}:{index}")

    label_completeness = labelled_rows / total_rows if total_rows else 0.0
    provenance_completeness = provenance_complete_rows / total_rows if total_rows else 0.0
    if label_completeness < minimum_label_completeness:
        violations.append("label_completeness_below_threshold")
    if provenance_completeness < minimum_label_completeness:
        violations.append("label_provenance_completeness_below_threshold")
    unused_sources = sorted(source_ids - referenced_sources)
    if unused_sources:
        violations.extend(f"registered_source_not_used_by_labels:{sid}" for sid in unused_sources)

    report: dict[str, Any] = {
        "readiness_schema": "omegaplus-historical-dataset-readiness-v1",
        "dataset_fingerprint": dataset.get("dataset_fingerprint"),
        "assessment_timestamp_utc": assessed_at_utc,
        "coverage": {
            "competition_seasons_assessed": len(coverage_rows),
            "mean_coverage_ratio": round(sum(x["coverage_ratio"] for x in coverage_rows) / len(coverage_rows), 8),
            "minimum_required_ratio": minimum_coverage_ratio,
            "entries": coverage_rows,
        },
        "sources": {
            "registered_count": len(source_rows),
            "minimum_required_reliability": minimum_source_reliability,
            "maximum_verification_age_days": maximum_source_age_days,
            "entries": sorted(source_rows, key=lambda x: x["source_id"]),
        },
        "labels": {
            "total_rows": total_rows, "final_label_rows": labelled_rows,
            "label_completeness": round(label_completeness, 8),
            "complete_provenance_rows": provenance_complete_rows,
            "provenance_completeness": round(provenance_completeness, 8),
            "minimum_required_completeness": minimum_label_completeness,
        },
        "violations": sorted(set(violations)),
        "ready_for_next_research_gate": not violations,
        "data_modified": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
    }
    report["readiness_report_fingerprint"] = _fingerprint(report)
    return report

"""Consolidated, read-only preflight for the Over 2.5 research dataset."""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any


def assess_over_2_5_training_preflight(
    *,
    dataset_readiness: Mapping[str, Any],
    dataset_quality: Mapping[str, Any],
    feature_temporal_integrity: Mapping[str, Any],
    feature_dependency_lineage: Mapping[str, Any],
    label_eligibility: Mapping[str, Any],
    minimum_label_eligibility_ratio: float = 0.98,
) -> dict[str, Any]:
    """Combine existing audit reports into one research-preflight decision.

    This does not execute training. It requires consistent dataset fingerprints
    from readiness, quality, and temporal reports; explicit passing results
    from quality/temporal/dependency audits; a ready readiness report; and a
    minimum point-in-time Over 2.5 label-eligibility ratio.
    """
    reports = {
        "dataset_readiness": dataset_readiness,
        "dataset_quality": dataset_quality,
        "feature_temporal_integrity": feature_temporal_integrity,
        "feature_dependency_lineage": feature_dependency_lineage,
        "label_eligibility": label_eligibility,
    }
    for name, report in reports.items():
        if not isinstance(report, Mapping):
            raise ValueError(f"{name} must be a report mapping")

    if isinstance(minimum_label_eligibility_ratio, bool) or not isinstance(
        minimum_label_eligibility_ratio, (int, float)
    ):
        raise ValueError("minimum_label_eligibility_ratio must be between zero and one")
    if not 0 <= float(minimum_label_eligibility_ratio) <= 1:
        raise ValueError("minimum_label_eligibility_ratio must be between zero and one")

    fingerprints = {
        name: reports[name].get("dataset_fingerprint")
        for name in ("dataset_readiness", "dataset_quality", "feature_temporal_integrity")
    }
    if any(not isinstance(value, str) or not value.strip() for value in fingerprints.values()):
        raise ValueError("readiness, quality, and temporal reports must include dataset_fingerprint")
    if len(set(fingerprints.values())) != 1:
        raise ValueError("dataset fingerprints do not match across readiness, quality, and temporal reports")

    failures: list[str] = []
    if dataset_readiness.get("ready_for_next_research_gate") is not True:
        failures.append("dataset_readiness_gate_failed")
    if dataset_quality.get("passed") is not True:
        failures.append("dataset_quality_gate_failed")
    if feature_temporal_integrity.get("passed") is not True:
        failures.append("feature_temporal_integrity_gate_failed")
    if feature_dependency_lineage.get("passed") is not True:
        failures.append("feature_dependency_lineage_gate_failed")

    market = label_eligibility.get("market")
    if market != "over_2_5":
        failures.append("unsupported_or_missing_label_market")
    total = label_eligibility.get("record_count")
    eligible = label_eligibility.get("eligible_label_count")
    if (
        isinstance(total, bool) or not isinstance(total, int) or total <= 0
        or isinstance(eligible, bool) or not isinstance(eligible, int)
        or eligible < 0 or eligible > total
    ):
        raise ValueError("label_eligibility must include valid positive record_count and eligible_label_count")
    eligibility_ratio = eligible / total
    if eligibility_ratio < float(minimum_label_eligibility_ratio):
        failures.append("point_in_time_label_eligibility_below_threshold")

    return {
        "preflight_schema": "omegaplus-over-2-5-training-preflight-v1",
        "market": "over_2_5",
        "dataset_fingerprint": next(iter(fingerprints.values())),
        "component_status": {
            "dataset_readiness": "passed" if dataset_readiness.get("ready_for_next_research_gate") is True else "failed",
            "dataset_quality": "passed" if dataset_quality.get("passed") is True else "failed",
            "feature_temporal_integrity": "passed" if feature_temporal_integrity.get("passed") is True else "failed",
            "feature_dependency_lineage": "passed" if feature_dependency_lineage.get("passed") is True else "failed",
            "label_eligibility": "passed" if eligibility_ratio >= float(minimum_label_eligibility_ratio) and market == "over_2_5" else "failed",
        },
        "label_eligibility": {
            "eligible_count": eligible,
            "record_count": total,
            "ratio": round(eligibility_ratio, 8),
            "minimum_required_ratio": float(minimum_label_eligibility_ratio),
        },
        "failures": sorted(set(failures)),
        "ready_for_next_research_gate": not failures,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "market_activation_changed": False,
        "data_modified": False,
        "production_ready": False,
        "limitations": [
            "This is a consolidated preflight over supplied reports; it does not rerun their underlying audits.",
            "The caller-supplied reports and dataset fingerprint are not independently authenticated.",
            "A passing preflight is not model-training authorization or evidence of predictive performance.",
            "Historical provider corroboration remains a separate evidence diagnostic and is not silently treated as proof of result truth.",
        ],
    }

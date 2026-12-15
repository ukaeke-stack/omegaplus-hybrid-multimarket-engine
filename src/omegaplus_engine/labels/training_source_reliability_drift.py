"""Monitor historical provider reporting reliability for deterioration.

The monitor consumes immutable TRAINING-09 evaluation reports. It does not
persist history; callers are responsible for retaining and supplying an
append-only, correctly ordered report series.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any

_SCHEMA = "omegaplus-training-source-reliability-v1"


def _hash(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _time(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} is not a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _rate(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= value <= 1:
        raise ValueError(f"{field} must be a finite rate between zero and one")
    return float(value)


def _policy(value: Mapping[str, Any]) -> dict[str, Any]:
    keys = {
        "minimum_historical_periods",
        "minimum_paired_samples_per_period",
        "maximum_agreement_rate_drop",
        "maximum_coverage_rate_drop",
        "minimum_latest_agreement_rate",
        "minimum_latest_coverage_rate",
    }
    if not isinstance(value, Mapping) or set(value) != keys:
        raise ValueError(f"policy must contain exactly: {', '.join(sorted(keys))}")
    periods = value["minimum_historical_periods"]
    samples = value["minimum_paired_samples_per_period"]
    if isinstance(periods, bool) or not isinstance(periods, int) or periods < 1:
        raise ValueError("minimum_historical_periods must be a positive integer")
    if isinstance(samples, bool) or not isinstance(samples, int) or samples < 1:
        raise ValueError("minimum_paired_samples_per_period must be a positive integer")
    return {
        "minimum_historical_periods": periods,
        "minimum_paired_samples_per_period": samples,
        "maximum_agreement_rate_drop": _rate(value["maximum_agreement_rate_drop"], "maximum_agreement_rate_drop"),
        "maximum_coverage_rate_drop": _rate(value["maximum_coverage_rate_drop"], "maximum_coverage_rate_drop"),
        "minimum_latest_agreement_rate": _rate(value["minimum_latest_agreement_rate"], "minimum_latest_agreement_rate"),
        "minimum_latest_coverage_rate": _rate(value["minimum_latest_coverage_rate"], "minimum_latest_coverage_rate"),
    }


def monitor_training_source_reliability_history(
    evaluation_history: Sequence[Mapping[str, Any]],
    *,
    policy: Mapping[str, Any],
) -> dict[str, Any]:
    """Compare each source's latest evaluation with its prior-period baseline."""
    thresholds = _policy(policy)
    if not isinstance(evaluation_history, Sequence) or isinstance(evaluation_history, (str, bytes)):
        raise ValueError("evaluation_history must be a sequence")
    if len(evaluation_history) < thresholds["minimum_historical_periods"] + 1:
        raise ValueError("evaluation_history does not contain enough periods")

    periods: list[dict[str, Any]] = []
    seen_fingerprints: set[str] = set()
    previous_time: datetime | None = None
    for index, report in enumerate(evaluation_history):
        if not isinstance(report, Mapping):
            raise ValueError(f"evaluation_history[{index}] must be a mapping")
        if report.get("source_reliability_evaluation_schema") != _SCHEMA:
            raise ValueError(f"evaluation_history[{index}] has an unsupported report schema")
        fingerprint = report.get("source_reliability_report_fingerprint")
        if not isinstance(fingerprint, str) or not fingerprint.strip():
            raise ValueError(f"evaluation_history[{index}] is missing its report fingerprint")
        if fingerprint in seen_fingerprints:
            raise ValueError("evaluation_history contains a duplicate report fingerprint")
        seen_fingerprints.add(fingerprint)
        observed_at = _time(report.get("as_of_utc"), f"evaluation_history[{index}].as_of_utc")
        if previous_time is not None and observed_at <= previous_time:
            raise ValueError("evaluation_history must be strictly chronological with unique timestamps")
        previous_time = observed_at
        source_rows = report.get("sources")
        if not isinstance(source_rows, Mapping):
            raise ValueError(f"evaluation_history[{index}].sources must be a mapping")
        normalized: dict[str, dict[str, Any]] = {}
        for source_id, metrics in source_rows.items():
            if not isinstance(source_id, str) or not source_id.strip() or not isinstance(metrics, Mapping):
                raise ValueError(f"evaluation_history[{index}] contains an invalid source entry")
            paired = metrics.get("paired_sample_count")
            if isinstance(paired, bool) or not isinstance(paired, int) or paired < 0:
                raise ValueError(f"{source_id} paired_sample_count must be a non-negative integer")
            normalized[source_id] = {
                "paired_sample_count": paired,
                "agreement_rate": None if metrics.get("agreement_rate") is None else _rate(metrics["agreement_rate"], f"{source_id}.agreement_rate"),
                "reference_coverage_rate": _rate(metrics.get("reference_coverage_rate"), f"{source_id}.reference_coverage_rate"),
            }
        periods.append({"as_of_utc": observed_at.isoformat(), "fingerprint": fingerprint, "sources": normalized})

    latest = periods[-1]
    source_ids = sorted({source_id for period in periods for source_id in period["sources"]})
    source_reports: dict[str, Any] = {}
    alerts: list[str] = []

    for source_id in source_ids:
        historical = [
            period["sources"][source_id]
            for period in periods[:-1]
            if source_id in period["sources"]
            and period["sources"][source_id]["paired_sample_count"] >= thresholds["minimum_paired_samples_per_period"]
            and period["sources"][source_id]["agreement_rate"] is not None
        ]
        issues: list[str] = []
        if len(historical) < thresholds["minimum_historical_periods"]:
            issues.append("insufficient_qualified_historical_periods")
        current = latest["sources"].get(source_id)
        if current is None:
            issues.append("latest_period_missing")
            latest_agreement = latest_coverage = None
            latest_samples = 0
        else:
            latest_agreement = current["agreement_rate"]
            latest_coverage = current["reference_coverage_rate"]
            latest_samples = current["paired_sample_count"]
            if latest_samples < thresholds["minimum_paired_samples_per_period"]:
                issues.append("latest_period_below_minimum_sample")
            if latest_agreement is None:
                issues.append("latest_period_agreement_unavailable")
            elif latest_agreement < thresholds["minimum_latest_agreement_rate"]:
                issues.append("latest_agreement_below_policy")
            if latest_coverage < thresholds["minimum_latest_coverage_rate"]:
                issues.append("latest_coverage_below_policy")

        baseline_agreement = (
            sum(item["agreement_rate"] for item in historical) / len(historical)
            if historical else None
        )
        baseline_coverage = (
            sum(item["reference_coverage_rate"] for item in historical) / len(historical)
            if historical else None
        )
        agreement_drop = (
            baseline_agreement - latest_agreement
            if baseline_agreement is not None and latest_agreement is not None else None
        )
        coverage_drop = (
            baseline_coverage - latest_coverage
            if baseline_coverage is not None and latest_coverage is not None else None
        )
        if agreement_drop is not None and agreement_drop > thresholds["maximum_agreement_rate_drop"]:
            issues.append("agreement_deterioration_exceeds_policy")
        if coverage_drop is not None and coverage_drop > thresholds["maximum_coverage_rate_drop"]:
            issues.append("coverage_deterioration_exceeds_policy")

        source_reports[source_id] = {
            "qualified_historical_period_count": len(historical),
            "latest_as_of_utc": latest["as_of_utc"],
            "latest_paired_sample_count": latest_samples,
            "baseline_mean_agreement_rate": baseline_agreement,
            "latest_agreement_rate": latest_agreement,
            "agreement_rate_drop": agreement_drop,
            "baseline_mean_coverage_rate": baseline_coverage,
            "latest_coverage_rate": latest_coverage,
            "coverage_rate_drop": coverage_drop,
            "issues": sorted(set(issues)),
            "alert": bool(issues),
        }
        alerts.extend(f"{source_id}:{issue}" for issue in set(issues))

    payload = {
        "source_reliability_history_monitor_schema": "omegaplus-training-source-reliability-history-v1",
        "evaluation_period_count": len(periods),
        "periods": [{"as_of_utc": p["as_of_utc"], "report_fingerprint": p["fingerprint"]} for p in periods],
        "policy": thresholds,
        "sources": source_reports,
        "alert_count": len(alerts),
        "alerts": sorted(alerts),
        "passed": bool(source_reports) and not alerts,
        "history_persisted": False,
        "historical_reports_mutated": False,
        "provider_forecast_accuracy_measured": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
        "limitations": [
            "The caller must retain and supply the complete append-only evaluation history; this function does not store records.",
            "The baseline is the unweighted mean of qualified prior period rates, not a sample-size-weighted estimate.",
            "A period's agreement rate is conditional on paired records; coverage is reported separately.",
            "Threshold alerts are operational drift signals, not statistical significance tests or proof of provider misconduct.",
            "Changes in competition mix, match selection, reference quality or collection methods can create apparent drift.",
            "The monitor only supports the Over 2.5 result-reporting evaluation schema.",
        ],
    }
    payload["history_monitor_fingerprint"] = _hash(payload)
    return payload

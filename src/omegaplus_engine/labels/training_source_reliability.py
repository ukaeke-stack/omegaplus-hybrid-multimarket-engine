"""Measure historical provider-reported Over 2.5 outcomes against approved references.

This evaluates reporting agreement after matches finish. It is not a forecast
skill score and must not be interpreted as evidence of pre-match prediction
accuracy.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import math
from typing import Any

_MARKET = "over_2_5"
_SPLITS = ("train", "validation", "test")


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


def _binary(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value not in (0, 1):
        raise ValueError(f"{field} must be integer 0 or 1")
    return value


def _policy(value: Mapping[str, Any]) -> dict[str, Any]:
    keys = {
        "minimum_paired_samples",
        "minimum_reference_coverage",
        "minimum_agreement_rate",
    }
    if not isinstance(value, Mapping) or set(value) != keys:
        raise ValueError(f"policy must contain exactly: {', '.join(sorted(keys))}")
    count = value["minimum_paired_samples"]
    if isinstance(count, bool) or not isinstance(count, int) or count < 1:
        raise ValueError("minimum_paired_samples must be a positive integer")
    normalized: dict[str, Any] = {"minimum_paired_samples": count}
    for key in ("minimum_reference_coverage", "minimum_agreement_rate"):
        number = value[key]
        if isinstance(number, bool) or not isinstance(number, (int, float)) or not math.isfinite(float(number)) or not 0 <= number <= 1:
            raise ValueError(f"{key} must be between zero and one")
        normalized[key] = float(number)
    return normalized


def _wilson(successes: int, trials: int, z: float = 1.959963984540054) -> dict[str, float] | None:
    if trials == 0:
        return None
    rate = successes / trials
    denominator = 1 + z * z / trials
    centre = (rate + z * z / (2 * trials)) / denominator
    margin = z * math.sqrt((rate * (1 - rate) / trials) + (z * z / (4 * trials * trials))) / denominator
    return {"lower": max(0.0, centre - margin), "upper": min(1.0, centre + margin)}


def evaluate_training_source_reliability(
    source_observations: Sequence[Mapping[str, Any]],
    reference_outcomes: Sequence[Mapping[str, Any]],
    *,
    reference_approval: Mapping[str, Any],
    policy: Mapping[str, Any],
    as_of_utc: str,
) -> dict[str, Any]:
    """Evaluate provider result-report agreement using an explicitly approved reference set.

    Each observation and reference record describes a finalized Over 2.5
    outcome. Coverage is measured against all approved reference match IDs;
    agreement is measured only on matched provider/reference pairs.
    """
    thresholds = _policy(policy)
    as_of = _time(as_of_utc, "as_of_utc")
    if not isinstance(reference_approval, Mapping):
        raise ValueError("reference_approval must be a mapping")
    required_approval = {
        "approved", "reviewer_id", "approval_evidence_ref",
        "independence_attestation_ref", "reference_set_id",
    }
    if set(reference_approval) != required_approval:
        raise ValueError(f"reference_approval must contain exactly: {', '.join(sorted(required_approval))}")
    if reference_approval["approved"] is not True:
        raise ValueError("reference outcomes require explicit approval")
    for field in required_approval - {"approved"}:
        if not isinstance(reference_approval[field], str) or not reference_approval[field].strip():
            raise ValueError(f"reference_approval.{field} must be a non-empty string")

    if not isinstance(reference_outcomes, Sequence) or isinstance(reference_outcomes, (str, bytes)) or not reference_outcomes:
        raise ValueError("reference_outcomes must be a non-empty sequence")
    references: dict[str, dict[str, Any]] = {}
    reference_source_ids: set[str] = set()
    for index, row in enumerate(reference_outcomes):
        if not isinstance(row, Mapping):
            raise ValueError(f"reference_outcomes[{index}] must be a mapping")
        match_id = row.get("target_match_id")
        source_id = row.get("reference_source_id")
        if not isinstance(match_id, str) or not match_id.strip():
            raise ValueError(f"reference_outcomes[{index}].target_match_id is required")
        if match_id in references:
            raise ValueError(f"duplicate reference target: {match_id}")
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError(f"reference_outcomes[{index}].reference_source_id is required")
        if row.get("market_id") != _MARKET:
            raise ValueError(f"reference_outcomes[{index}] has unsupported market_id")
        if row.get("result_status") != "final":
            raise ValueError(f"reference_outcomes[{index}] must have result_status final")
        available = _time(row.get("verified_at_utc"), f"reference_outcomes[{index}].verified_at_utc")
        if available > as_of:
            raise ValueError(f"reference_outcomes[{index}] is verified after as_of_utc")
        for field in ("evidence_ref", "source_url"):
            if not isinstance(row.get(field), str) or not row[field].strip():
                raise ValueError(f"reference_outcomes[{index}].{field} is required")
        references[match_id] = {
            "outcome": _binary(row.get("outcome"), f"reference_outcomes[{index}].outcome"),
            "reference_source_id": source_id,
            "verified_at_utc": available.isoformat(),
            "evidence_ref": row["evidence_ref"],
            "source_url": row["source_url"],
        }
        reference_source_ids.add(source_id)

    if not isinstance(source_observations, Sequence) or isinstance(source_observations, (str, bytes)):
        raise ValueError("source_observations must be a sequence")
    observations: dict[str, dict[str, dict[str, Any]]] = {}
    for index, row in enumerate(source_observations):
        if not isinstance(row, Mapping):
            raise ValueError(f"source_observations[{index}] must be a mapping")
        source_id, match_id = row.get("source_id"), row.get("target_match_id")
        if not isinstance(source_id, str) or not source_id.strip() or not isinstance(match_id, str) or not match_id.strip():
            raise ValueError(f"source_observations[{index}] requires source_id and target_match_id")
        if row.get("market_id") != _MARKET or row.get("result_status") != "final":
            raise ValueError(f"source_observations[{index}] must be a final {_MARKET} observation")
        if match_id not in references:
            raise ValueError(f"source_observations[{index}] has no approved reference target")
        if source_id in reference_source_ids:
            raise ValueError("evaluated source must differ from every reference source ID")
        available = _time(row.get("available_at_utc"), f"source_observations[{index}].available_at_utc")
        if available > as_of:
            raise ValueError(f"source_observations[{index}] is available after as_of_utc")
        if not isinstance(row.get("evidence_ref"), str) or not row["evidence_ref"].strip():
            raise ValueError(f"source_observations[{index}].evidence_ref is required")
        if not isinstance(row.get("source_url"), str) or not row["source_url"].strip():
            raise ValueError(f"source_observations[{index}].source_url is required")
        by_match = observations.setdefault(source_id, {})
        if match_id in by_match:
            raise ValueError(f"duplicate observation for source {source_id} and target {match_id}")
        by_match[match_id] = {
            "outcome": _binary(row.get("outcome"), f"source_observations[{index}].outcome"),
            "available_at_utc": available.isoformat(),
            "evidence_ref": row["evidence_ref"],
            "source_url": row["source_url"],
        }

    source_reports: dict[str, Any] = {}
    failures: list[str] = []
    denominator = len(references)
    for source_id in sorted(observations):
        reported = observations[source_id]
        matched = sorted(set(reported) & set(references))
        agreements = [match_id for match_id in matched if reported[match_id]["outcome"] == references[match_id]["outcome"]]
        mismatches = [match_id for match_id in matched if reported[match_id]["outcome"] != references[match_id]["outcome"]]
        paired = len(matched)
        coverage = paired / denominator
        agreement = len(agreements) / paired if paired else None
        issues: list[str] = []
        if paired < thresholds["minimum_paired_samples"]:
            issues.append("insufficient_paired_samples")
        if coverage < thresholds["minimum_reference_coverage"]:
            issues.append("reference_coverage_below_policy")
        if agreement is None or agreement < thresholds["minimum_agreement_rate"]:
            issues.append("agreement_below_policy")
        source_reports[source_id] = {
            "reference_sample_count": denominator,
            "reported_sample_count": len(reported),
            "paired_sample_count": paired,
            "missing_reference_match_count": denominator - paired,
            "reference_coverage_rate": coverage,
            "agreement_count": len(agreements),
            "mismatch_count": len(mismatches),
            "agreement_rate": agreement,
            "agreement_rate_wilson_95_ci": _wilson(len(agreements), paired),
            "mismatch_target_ids": mismatches,
            "issues": issues,
            "passed": not issues,
        }
        failures.extend(f"{source_id}:{issue}" for issue in issues)

    payload = {
        "source_reliability_evaluation_schema": "omegaplus-training-source-reliability-v1",
        "market_id": _MARKET,
        "reference_set_id": reference_approval["reference_set_id"],
        "reference_approval": dict(reference_approval),
        "reference_fingerprint": _hash(reference_outcomes),
        "observations_fingerprint": _hash(source_observations),
        "policy": thresholds,
        "as_of_utc": as_of.isoformat(),
        "reference_match_count": denominator,
        "evaluated_source_count": len(source_reports),
        "sources": source_reports,
        "passed": bool(source_reports) and not failures,
        "failures": sorted(failures),
        "reference_independence_technically_proven": False,
        "source_identity_independently_authenticated": False,
        "provider_forecast_accuracy_measured": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_ready": False,
        "limitations": [
            "This measures provider reporting agreement on finalized Over 2.5 outcomes, not pre-match forecast accuracy.",
            "A distinct reference_source_id and approval attestation do not technically prove source independence or correctness.",
            "Reference approval, evidence references and URLs are caller-supplied assertions; this function does not fetch or authenticate them.",
            "Agreement is conditional on paired records; missing observations reduce coverage and are not silently counted as disagreements.",
            "Confidence intervals describe binomial sampling uncertainty only and do not correct selection bias, dependence or systematic reference error.",
            "Results apply only to the supplied reference set, provider observations, policy and as-of timestamp.",
        ],
    }
    payload["source_reliability_report_fingerprint"] = _hash(payload)
    return payload

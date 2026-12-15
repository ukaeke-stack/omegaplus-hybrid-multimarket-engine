"""Fail-closed point-in-time eligibility audit for Over 2.5 historical labels.

This module checks label availability and provenance only. It does not train a
model, authorize dataset use, or activate prediction markets.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any


def _timestamp(value: object, field: str) -> datetime | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be an ISO-8601 timestamp string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def audit_over_2_5_label_eligibility(
    rows: Sequence[Mapping[str, Any]],
    *,
    training_cutoff_utc: str,
) -> dict[str, Any]:
    """Audit whether settled Over 2.5 labels were knowable before a cutoff.

    Each row contains match_id, target_kickoff_utc, home_goals, away_goals,
    result_available_at_utc, label_observed_at_utc, label_evidence_status,
    and label_evidence_ref. Missing timestamps/evidence exclude a row;
    malformed timestamps and scores reject the input.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise ValueError("rows must be a sequence")
    cutoff = _timestamp(training_cutoff_utc, "training_cutoff_utc")
    if cutoff is None:
        raise ValueError("training_cutoff_utc is required")

    seen: set[str] = set()
    entries: list[dict[str, Any]] = []
    for index, row in enumerate(rows):
        prefix = f"rows[{index}]"
        if not isinstance(row, Mapping):
            raise ValueError(f"{prefix} must be an object")
        match_id = row.get("match_id")
        if not isinstance(match_id, str) or not match_id.strip():
            raise ValueError(f"{prefix}.match_id must be a non-empty string")
        match_id = match_id.strip()
        if match_id in seen:
            raise ValueError(f"duplicate match_id: {match_id}")
        seen.add(match_id)

        score: list[int] = []
        for field in ("home_goals", "away_goals"):
            value = row.get(field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{prefix}.{field} must be a non-negative integer")
            score.append(value)

        kickoff = _timestamp(row.get("target_kickoff_utc"), f"{prefix}.target_kickoff_utc")
        available = _timestamp(row.get("result_available_at_utc"), f"{prefix}.result_available_at_utc")
        observed = _timestamp(row.get("label_observed_at_utc"), f"{prefix}.label_observed_at_utc")
        state = row.get("label_evidence_status")
        evidence_ref = row.get("label_evidence_ref")
        reasons: list[str] = []

        if kickoff is None:
            reasons.append("target_kickoff_missing")
        elif kickoff >= cutoff:
            reasons.append("target_not_kicked_off_before_training_cutoff")

        if available is None:
            reasons.append("result_availability_timestamp_missing")
        elif kickoff is not None and available < kickoff:
            reasons.append("result_available_before_target_kickoff")
        elif available >= cutoff:
            reasons.append("result_not_available_by_training_cutoff")

        if observed is None:
            reasons.append("label_observation_timestamp_missing")
        elif available is not None and observed < available:
            reasons.append("label_observed_before_result_availability")
        elif observed >= cutoff:
            reasons.append("label_observed_after_training_cutoff")

        if state != "verified":
            reasons.append("label_evidence_not_verified")
        if not isinstance(evidence_ref, str) or not evidence_ref.strip():
            reasons.append("label_evidence_reference_missing")

        entries.append({
            "match_id": match_id,
            "home_goals": score[0],
            "away_goals": score[1],
            "over_2_5_label": score[0] + score[1] >= 3,
            "eligible_for_over_2_5_supervised_label_history": not reasons,
            "exclusion_reasons": sorted(set(reasons)),
            "target_kickoff_utc": kickoff.isoformat().replace("+00:00", "Z") if kickoff else None,
            "result_available_at_utc": available.isoformat().replace("+00:00", "Z") if available else None,
            "label_observed_at_utc": observed.isoformat().replace("+00:00", "Z") if observed else None,
        })

    counts = Counter(reason for item in entries for reason in item["exclusion_reasons"])
    eligible = sum(item["eligible_for_over_2_5_supervised_label_history"] for item in entries)
    return {
        "label_eligibility_schema": "omegaplus-over-2-5-label-eligibility-v1",
        "market": "over_2_5",
        "training_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "record_count": len(entries),
        "eligible_label_count": eligible,
        "excluded_label_count": len(entries) - eligible,
        "exclusion_reason_counts": dict(sorted(counts.items())),
        "entries": entries,
        "data_modified": False,
        "model_training_authorized": False,
        "market_activation_changed": False,
        "limitations": [
            "The audit trusts supplied result-availability timestamps and evidence-review states; it does not independently verify them.",
            "A verified evidence reference does not prove the underlying result is correct.",
            "Eligibility is limited to point-in-time Over 2.5 label history and does not establish dataset representativeness or legal rights.",
        ],
    }

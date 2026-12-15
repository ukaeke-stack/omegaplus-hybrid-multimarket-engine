"""Source provenance and quality diagnostics for evaluation strata.

Diagnostics are descriptive. They never weight forecasts or convert missing
rights/coverage evidence into an approval.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from typing import Any

_RIGHTS_STATES = {
    "commercial_use_reviewed",
    "research_only_permission_required",
    "permission_pending",
    "unknown",
}


def _timestamp(value: object, field: str) -> datetime | None:
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _validated_rights_registry(
    source_rights_states: Mapping[str, str] | None,
) -> dict[str, str]:
    if source_rights_states is None:
        return {}
    if not isinstance(source_rights_states, Mapping):
        raise ValueError("source_rights_states must be a mapping")
    normalized: dict[str, str] = {}
    for source_id, state in source_rights_states.items():
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("rights registry source IDs must be non-empty strings")
        key = source_id.strip()
        if key in normalized:
            raise ValueError(f"duplicate rights registry source ID after trimming: {key}")
        if not isinstance(state, str) or state not in _RIGHTS_STATES:
            raise ValueError(f"unsupported rights state for {key}: {state}")
        normalized[key] = state
    return normalized


def audit_source_quality(
    rows: Sequence[Mapping[str, Any]],
    *,
    source_rights_states: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Summarize provenance completeness, source mix, and retrieval lag.

    Each row may contain source_id (or source), retrieved_at_utc, kickoff_utc,
    and evidence_ref. Rights states are supplied from a separately reviewed
    registry; absent mappings remain unknown.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise ValueError("rows must be a sequence")
    rights = _validated_rights_registry(source_rights_states)
    counts: Counter[str] = Counter()
    lags: list[float] = []
    missing_source = missing_retrieval = missing_evidence = 0
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"rows[{index}] must be an object")
        source_id = row.get("source_id") or row.get("source")
        if not isinstance(source_id, str) or not source_id.strip():
            missing_source += 1
        else:
            counts[source_id.strip()] += 1
        retrieved = _timestamp(row.get("retrieved_at_utc"), "retrieved_at_utc")
        kickoff = _timestamp(row.get("kickoff_utc"), "kickoff_utc")
        if retrieved is None:
            missing_retrieval += 1
        elif kickoff is not None:
            if retrieved < kickoff:
                raise ValueError(f"rows[{index}] retrieval timestamp precedes kickoff")
            lags.append((retrieved - kickoff).total_seconds() / 3600)
        evidence_ref = row.get("evidence_ref")
        if not isinstance(evidence_ref, str) or not evidence_ref.strip():
            missing_evidence += 1

    n = len(rows)
    known_sources = sorted(counts)
    rights_counts: Counter[str] = Counter()
    for source_id in known_sources:
        rights_counts[rights.get(source_id, "unknown")] += 1
    return {
        "record_count": n,
        "distinct_sources": len(known_sources),
        "source_record_counts": dict(sorted(counts.items())),
        "missing_source_records": missing_source,
        "missing_retrieval_timestamps": missing_retrieval,
        "missing_evidence_references": missing_evidence,
        "source_attribution_rate": (n - missing_source) / n if n else 0.0,
        "retrieval_timestamp_rate": (n - missing_retrieval) / n if n else 0.0,
        "evidence_reference_rate": (n - missing_evidence) / n if n else 0.0,
        "retrieval_lag_hours": {
            "observed_count": len(lags),
            "mean": sum(lags) / len(lags) if lags else None,
            "maximum": max(lags) if lags else None,
        },
        "rights_states_by_source": dict(sorted(rights_counts.items())),
        "rights_unknown_sources": sorted(
            source_id for source_id in known_sources
            if rights.get(source_id, "unknown") == "unknown"
        ),
        "status": (
            "incomplete_provenance"
            if missing_source or missing_retrieval or missing_evidence
            else "provenance_observed_rights_require_review"
        ),
        "forecast_weighting_applied": False,
        "limitations": [
            "Observed records do not establish full fixture or season coverage.",
            "Distinct source labels do not prove independent providers or independent evidence.",
            "Retrieval lag is not the same as result-availability time used for leakage control.",
            "Source rights states are registry declarations, not legal conclusions.",
            "No source reliability weighting or automatic source approval is applied.",
        ],
    }

"""Read-only corroboration audit for historical match-score observations.

Provider groups must come from an explicitly reviewed registry. Source labels
alone never establish provider independence.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

_EVIDENCE_STATES = {"verified", "unverified", "missing", "conflicting"}


def audit_historical_evidence(
    rows: Sequence[Mapping[str, Any]],
    *,
    reviewed_provider_groups: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Audit per-match score agreement and evidence provenance.

    Each observation requires match_id, source_id, home_goals, away_goals,
    evidence_status, and evidence_ref. A provider-group mapping is considered
    reviewed metadata supplied by an upstream human-controlled registry; this
    function does not verify corporate ownership or evidence URLs.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise ValueError("rows must be a sequence")
    if reviewed_provider_groups is None:
        reviewed_provider_groups = {}
    if not isinstance(reviewed_provider_groups, Mapping):
        raise ValueError("reviewed_provider_groups must be a mapping")

    groups: dict[str, str] = {}
    for source_id, group_id in reviewed_provider_groups.items():
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("provider registry source IDs must be non-empty strings")
        if not isinstance(group_id, str) or not group_id.strip():
            raise ValueError("provider registry group IDs must be non-empty strings")
        key = source_id.strip()
        if key in groups:
            raise ValueError(f"duplicate provider source ID after trimming: {key}")
        groups[key] = group_id.strip()

    by_match: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"rows[{index}] must be an object")
        match_id = row.get("match_id")
        source_id = row.get("source_id")
        if not isinstance(match_id, str) or not match_id.strip():
            raise ValueError(f"rows[{index}].match_id must be a non-empty string")
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError(f"rows[{index}].source_id must be a non-empty string")
        score = []
        for field in ("home_goals", "away_goals"):
            value = row.get(field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"rows[{index}].{field} must be a non-negative integer")
            score.append(value)
        state = row.get("evidence_status")
        if state not in _EVIDENCE_STATES:
            raise ValueError(f"rows[{index}].evidence_status is unsupported")
        evidence_ref = row.get("evidence_ref")
        if state == "verified" and (
            not isinstance(evidence_ref, str) or not evidence_ref.strip()
        ):
            raise ValueError(f"rows[{index}] verified evidence requires evidence_ref")
        source = source_id.strip()
        by_match[match_id.strip()].append({
            "source_id": source,
            "score": tuple(score),
            "evidence_status": state,
            "evidence_ref_present": isinstance(evidence_ref, str) and bool(evidence_ref.strip()),
            "provider_group": groups.get(source),
        })

    results = []
    for match_id, observations in sorted(by_match.items()):
        score_set = {item["score"] for item in observations}
        provider_groups = {
            item["provider_group"] for item in observations
            if item["provider_group"] is not None
        }
        unknown_sources = sorted({
            item["source_id"] for item in observations
            if item["provider_group"] is None
        })
        evidence_complete = all(
            item["evidence_status"] == "verified" and item["evidence_ref_present"]
            for item in observations
        )
        if len(score_set) > 1 or any(
            item["evidence_status"] == "conflicting" for item in observations
        ):
            status = "conflicting_observations"
        elif not evidence_complete:
            status = "evidence_not_verified"
        elif unknown_sources:
            status = "provider_independence_unknown"
        elif len(provider_groups) < 2:
            status = "insufficient_independent_sources"
        else:
            status = "corroborated"
        results.append({
            "match_id": match_id,
            "status": status,
            "observation_count": len(observations),
            "distinct_source_count": len({item["source_id"] for item in observations}),
            "reviewed_provider_group_count": len(provider_groups),
            "unknown_provider_sources": unknown_sources,
            "observed_scores": [list(score) for score in sorted(score_set)],
        })

    return {
        "match_count": len(results),
        "results": results,
        "corroborated_match_count": sum(item["status"] == "corroborated" for item in results),
        "forecast_weighting_applied": False,
        "records_modified_or_removed": False,
        "limitations": [
            "Provider-group mappings are reviewed declarations and are not independently verified here.",
            "A non-empty evidence reference is not proof that the referenced page is authentic or correct.",
            "Agreement between providers does not prove the score is true; shared upstream feeds may remain.",
            "This audit does not determine legal rights, train models, or authorize dataset eligibility.",
        ],
    }

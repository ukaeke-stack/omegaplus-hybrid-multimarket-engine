"""Evidence-preserving anomaly analysis for reconciled provider fixtures.

This layer consumes the existing conservative reconciliation output. It does not
fuzzy-match fixtures, select a winning provider, rewrite scores, or alter source
health/permissions. Every discrepancy remains visible for review.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from enum import Enum
import hashlib
import json
from typing import Iterable

from omegaplus_engine.data.reconciliation import ReconciliationResult


class AnomalyKind(str, Enum):
    SCORE_DISAGREEMENT = "score_disagreement"
    KICKOFF_TIME_DIVERGENCE = "kickoff_time_divergence"
    RETRIEVAL_TIME_DIVERGENCE = "retrieval_time_divergence"
    SAME_PROVIDER_COMPARISON = "same_provider_comparison"


@dataclass(frozen=True, slots=True)
class CrossSourceAnomaly:
    kind: AnomalyKind
    left_match_id: str
    right_match_id: str
    left_source: str
    right_source: str
    observed_value: str
    threshold_value: str
    severity: str


def _validate_threshold(name: str, value: timedelta) -> None:
    if not isinstance(value, timedelta) or value < timedelta(0):
        raise ValueError(f"{name} must be a non-negative timedelta")


def _fingerprint(rows: Iterable[CrossSourceAnomaly]) -> str:
    serialized = []
    for row in rows:
        serialized.append({
            "kind": row.kind.value,
            "left_match_id": row.left_match_id,
            "right_match_id": row.right_match_id,
            "left_source": row.left_source,
            "right_source": row.right_source,
            "observed_value": row.observed_value,
            "threshold_value": row.threshold_value,
            "severity": row.severity,
        })
    serialized.sort(key=lambda item: (
        item["left_match_id"], item["right_match_id"], item["kind"],
        item["left_source"], item["right_source"],
    ))
    payload = json.dumps(serialized, sort_keys=True, separators=(",", ":"),
                         allow_nan=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def detect_cross_source_anomalies(
    reconciliation: ReconciliationResult,
    *,
    kickoff_warning_threshold: timedelta = timedelta(minutes=5),
    retrieval_warning_threshold: timedelta = timedelta(hours=1),
) -> dict:
    """Report score/time/provider anomalies without resolving disagreements.

    Score disagreements and same-provider comparisons are high severity.
    Time divergences are warnings once their configured thresholds are exceeded.
    Ambiguous and unmatched IDs from reconciliation are retained in the report.
    """
    if not isinstance(reconciliation, ReconciliationResult):
        raise TypeError("reconciliation must be ReconciliationResult")
    _validate_threshold("kickoff_warning_threshold", kickoff_warning_threshold)
    _validate_threshold("retrieval_warning_threshold", retrieval_warning_threshold)

    anomalies: list[CrossSourceAnomaly] = []
    for pair in reconciliation.matched:
        left, right = pair.left, pair.right
        if left.source.casefold() == right.source.casefold():
            anomalies.append(CrossSourceAnomaly(
                AnomalyKind.SAME_PROVIDER_COMPARISON, left.match_id, right.match_id,
                left.source, right.source, "same_source", "distinct_sources", "high",
            ))
        if pair.score_conflict:
            anomalies.append(CrossSourceAnomaly(
                AnomalyKind.SCORE_DISAGREEMENT, left.match_id, right.match_id,
                left.source, right.source,
                f"{left.home_goals}-{left.away_goals}|{right.home_goals}-{right.away_goals}",
                "exact_score_agreement", "high",
            ))
        kickoff_delta = abs(left.kickoff_utc - right.kickoff_utc)
        if kickoff_delta > kickoff_warning_threshold:
            anomalies.append(CrossSourceAnomaly(
                AnomalyKind.KICKOFF_TIME_DIVERGENCE, left.match_id, right.match_id,
                left.source, right.source, str(kickoff_delta.total_seconds()),
                str(kickoff_warning_threshold.total_seconds()), "warning",
            ))
        retrieval_delta = abs(left.retrieved_at_utc - right.retrieved_at_utc)
        if retrieval_delta > retrieval_warning_threshold:
            anomalies.append(CrossSourceAnomaly(
                AnomalyKind.RETRIEVAL_TIME_DIVERGENCE, left.match_id, right.match_id,
                left.source, right.source, str(retrieval_delta.total_seconds()),
                str(retrieval_warning_threshold.total_seconds()), "warning",
            ))

    anomalies.sort(key=lambda item: (
        item.left_match_id, item.right_match_id, item.kind.value,
        item.left_source, item.right_source,
    ))
    return {
        "anomaly_count": len(anomalies),
        "high_severity_count": sum(item.severity == "high" for item in anomalies),
        "warning_count": sum(item.severity == "warning" for item in anomalies),
        "anomalies": [
            {
                "kind": item.kind.value,
                "left_match_id": item.left_match_id,
                "right_match_id": item.right_match_id,
                "left_source": item.left_source,
                "right_source": item.right_source,
                "observed_value": item.observed_value,
                "threshold_value": item.threshold_value,
                "severity": item.severity,
            }
            for item in anomalies
        ],
        "ambiguous_left_ids": list(reconciliation.ambiguous_left_ids),
        "ambiguous_right_ids": list(reconciliation.ambiguous_right_ids),
        "unmatched_left_ids": list(reconciliation.unmatched_left_ids),
        "unmatched_right_ids": list(reconciliation.unmatched_right_ids),
        "score_conflict_pair_count": len(reconciliation.score_conflict_pairs),
        "fingerprint": _fingerprint(anomalies),
        "provider_selection_performed": False,
        "record_mutation_performed": False,
        "source_health_changed": False,
    }

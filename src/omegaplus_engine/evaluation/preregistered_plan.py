"""Immutable, fingerprinted pre-registration contract for model evaluation.

This records a protocol before holdout inspection. It does not prove that a
researcher actually refrained from inspecting the data or freeze external files.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence

_SHA256 = re.compile(r"[0-9a-f]{64}")
_ALLOWED_METRICS = {"log_loss", "brier_score"}


def _aware_utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _fingerprint(value: str, name: str) -> str:
    if not isinstance(value, str) or _SHA256.fullmatch(value) is None:
        raise ValueError(f"{name} must be a lowercase SHA-256 fingerprint")
    return value


@dataclass(frozen=True, slots=True)
class PreregisteredEvaluationPlan:
    schema: str
    plan_id: str
    registered_at_utc: str
    holdout_start_utc: str
    holdout_end_utc: str
    candidate_ids: tuple[str, ...]
    baseline_candidate_id: str
    candidate_artifact_fingerprints: tuple[tuple[str, str], ...]
    dataset_fingerprint: str
    primary_metric: str
    metric_direction: str
    paired_test_method: str
    family_alpha: float
    minimum_holdout_rows: int
    hypothesis_ids: tuple[str, ...]
    plan_fingerprint: str

    def to_dict(self) -> dict:
        """Return a JSON-compatible copy; the plan instance itself is frozen."""
        return asdict(self)


def create_preregistered_evaluation_plan(
    *,
    plan_id: str,
    registered_at_utc: datetime,
    holdout_start_utc: datetime,
    holdout_end_utc: datetime,
    candidate_ids: Sequence[str],
    baseline_candidate_id: str,
    candidate_artifact_fingerprints: Mapping[str, str],
    dataset_fingerprint: str,
    primary_metric: str,
    paired_test_method: str,
    family_alpha: float = 0.05,
    minimum_holdout_rows: int = 100,
) -> PreregisteredEvaluationPlan:
    """Create a deterministic plan fingerprint from pre-evaluation declarations.

    The registration timestamp must precede the holdout window. Callers should
    persist the returned plan and fingerprint in an append-only external audit
    store before obtaining or inspecting holdout outcomes.
    """
    if not isinstance(plan_id, str) or not plan_id.strip():
        raise ValueError("plan_id must be a non-empty string")
    registered = _aware_utc(registered_at_utc, "registered_at_utc")
    start = _aware_utc(holdout_start_utc, "holdout_start_utc")
    end = _aware_utc(holdout_end_utc, "holdout_end_utc")
    if registered >= start:
        raise ValueError("plan must be registered strictly before the holdout starts")
    if end <= start:
        raise ValueError("holdout_end_utc must be later than holdout_start_utc")

    if isinstance(candidate_ids, (str, bytes)) or not isinstance(candidate_ids, Sequence):
        raise ValueError("candidate_ids must be a sequence")
    ids = tuple(candidate_ids)
    if len(ids) < 2 or any(not isinstance(x, str) or not x.strip() for x in ids):
        raise ValueError("at least two non-empty candidate IDs are required")
    if len(set(ids)) != len(ids):
        raise ValueError("candidate IDs must be unique")
    if baseline_candidate_id not in ids:
        raise ValueError("baseline_candidate_id must be one of candidate_ids")

    if not isinstance(candidate_artifact_fingerprints, Mapping) or set(candidate_artifact_fingerprints) != set(ids):
        raise ValueError("candidate artifact fingerprints must cover exactly every candidate")
    artifacts = tuple(
        (candidate_id, _fingerprint(
            candidate_artifact_fingerprints[candidate_id],
            f"candidate_artifact_fingerprints[{candidate_id}]",
        ))
        for candidate_id in ids
    )
    dataset_fp = _fingerprint(dataset_fingerprint, "dataset_fingerprint")

    if not isinstance(primary_metric, str) or primary_metric not in _ALLOWED_METRICS:
        raise ValueError("primary_metric must be log_loss or brier_score")
    if not isinstance(paired_test_method, str) or not paired_test_method.strip():
        raise ValueError("paired_test_method must identify a pre-specified paired test")
    if isinstance(family_alpha, bool) or not isinstance(family_alpha, (int, float)):
        raise ValueError("family_alpha must be finite and between 0 and 1")
    alpha = float(family_alpha)
    if not math.isfinite(alpha) or not 0 < alpha < 1:
        raise ValueError("family_alpha must be finite and between 0 and 1")
    if isinstance(minimum_holdout_rows, bool) or not isinstance(minimum_holdout_rows, int) or minimum_holdout_rows < 2:
        raise ValueError("minimum_holdout_rows must be an integer of at least 2")

    hypotheses = tuple(
        f"{candidate_id}_vs_{baseline_candidate_id}"
        for candidate_id in ids if candidate_id != baseline_candidate_id
    )
    payload = {
        "schema": "omegaplus-preregistered-evaluation-plan-v1",
        "plan_id": plan_id,
        "registered_at_utc": registered.isoformat().replace("+00:00", "Z"),
        "holdout_start_utc": start.isoformat().replace("+00:00", "Z"),
        "holdout_end_utc": end.isoformat().replace("+00:00", "Z"),
        "candidate_ids": ids,
        "baseline_candidate_id": baseline_candidate_id,
        "candidate_artifact_fingerprints": artifacts,
        "dataset_fingerprint": dataset_fp,
        "primary_metric": primary_metric,
        "metric_direction": "lower_is_better",
        "paired_test_method": paired_test_method,
        "family_alpha": alpha,
        "minimum_holdout_rows": minimum_holdout_rows,
        "hypothesis_ids": hypotheses,
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)
    plan_fp = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return PreregisteredEvaluationPlan(**payload, plan_fingerprint=plan_fp)

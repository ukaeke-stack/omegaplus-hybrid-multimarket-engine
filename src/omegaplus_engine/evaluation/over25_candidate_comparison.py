"""Paired, common-fixture comparison of frozen Over 2.5 model candidates.

This module compares supplied probabilities; it never fits models, selects a
production champion, tunes thresholds, or grants downstream authorization.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
import hashlib
import json
import math
import re

from omegaplus_engine.validation.metrics import binary_classification_metrics

_SHA256 = re.compile(r"[0-9a-f]{64}")


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def compare_over25_candidates_on_common_holdout(
    rows: Sequence[Mapping],
    *,
    candidate_ids: Sequence[str],
    fit_cutoffs_utc: Mapping[str, datetime],
    evaluation_cutoff_utc: datetime,
    minimum_rows: int = 100,
    probability_threshold: float = 0.5,
    calibration_bins: int = 10,
) -> dict:
    """Compare candidate probabilities on exactly the same ordered fixtures.

    Each row contains match_id, kickoff_utc, label, feature_evidence_fingerprint,
    and a probabilities mapping keyed by every candidate ID.
    """
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)):
        raise ValueError("rows must be a sequence")
    if isinstance(candidate_ids, (str, bytes)) or not isinstance(candidate_ids, Sequence):
        raise ValueError("candidate_ids must be a sequence")
    ids = list(candidate_ids)
    if len(ids) < 2 or any(not isinstance(x, str) or not x.strip() for x in ids):
        raise ValueError("at least two non-empty candidate IDs are required")
    if len(set(ids)) != len(ids):
        raise ValueError("candidate IDs must be unique")
    if not isinstance(fit_cutoffs_utc, Mapping) or set(fit_cutoffs_utc) != set(ids):
        raise ValueError("fit_cutoffs_utc must provide exactly one cutoff per candidate")
    if isinstance(minimum_rows, bool) or not isinstance(minimum_rows, int) or minimum_rows < 1:
        raise ValueError("minimum_rows must be a positive integer")
    if len(rows) < minimum_rows:
        raise ValueError(f"at least {minimum_rows} common holdout rows are required")

    cutoffs = {key: _utc(value, f"fit_cutoffs_utc[{key}]") for key, value in fit_cutoffs_utc.items()}
    evaluation_cutoff = _utc(evaluation_cutoff_utc, "evaluation_cutoff_utc")
    if any(evaluation_cutoff <= cutoff for cutoff in cutoffs.values()):
        raise ValueError("evaluation cutoff must be later than every candidate fit cutoff")

    seen: set[str] = set()
    previous: datetime | None = None
    labels: list[int] = []
    probabilities = {key: [] for key in ids}
    common_rows: list[dict] = []
    for index, row in enumerate(rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"rows[{index}] must be a mapping")
        match_id = row.get("match_id")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in seen:
            raise ValueError("holdout match IDs must be unique and non-empty")
        seen.add(match_id)
        kickoff = _utc(row.get("kickoff_utc"), f"rows[{index}].kickoff_utc")
        if previous is not None and kickoff < previous:
            raise ValueError("common holdout rows must be chronologically ordered")
        previous = kickoff
        if kickoff >= evaluation_cutoff:
            raise ValueError(f"fixture {match_id} is not before evaluation cutoff")
        if any(kickoff < cutoff for cutoff in cutoffs.values()):
            raise ValueError(f"fixture {match_id} overlaps at least one candidate's training period")
        label = row.get("label")
        if isinstance(label, bool) or label not in (0, 1):
            raise ValueError(f"rows[{index}].label must be 0 or 1")
        evidence = row.get("feature_evidence_fingerprint")
        if not isinstance(evidence, str) or _SHA256.fullmatch(evidence) is None:
            raise ValueError(f"rows[{index}] requires a lowercase SHA-256 feature evidence fingerprint")
        supplied = row.get("probabilities")
        if not isinstance(supplied, Mapping) or set(supplied) != set(ids):
            raise ValueError(f"rows[{index}].probabilities must contain exactly every candidate")
        scored = {}
        for candidate_id in ids:
            value = supplied[candidate_id]
            if isinstance(value, bool):
                raise ValueError(f"probability for {candidate_id} must be finite and in [0, 1]")
            try:
                probability = float(value)
            except (TypeError, ValueError, OverflowError) as exc:
                raise ValueError(f"probability for {candidate_id} must be finite and in [0, 1]") from exc
            if not math.isfinite(probability) or not 0 <= probability <= 1:
                raise ValueError(f"probability for {candidate_id} must be finite and in [0, 1]")
            probabilities[candidate_id].append(probability)
            scored[candidate_id] = probability
        labels.append(int(label))
        common_rows.append({
            "match_id": match_id,
            "kickoff_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "label": int(label),
            "feature_evidence_fingerprint": evidence,
            "probabilities": scored,
        })

    if set(labels) != {0, 1}:
        raise ValueError("common holdout must contain both Over and Under outcomes")

    results = []
    for candidate_id in ids:
        metrics = binary_classification_metrics(
            labels,
            probabilities[candidate_id],
            threshold=probability_threshold,
            calibration_bins=calibration_bins,
        )
        results.append({"candidate_id": candidate_id, "metrics": metrics})

    # Deterministic descriptive ordering only; not a statistical champion decision.
    ranked = sorted(results, key=lambda item: (
        item["metrics"]["log_loss"],
        item["metrics"]["brier_score"],
        item["candidate_id"],
    ))
    evidence_payload = {
        "schema": "omegaplus-over25-common-holdout-comparison-v1",
        "market_scope": "over_2_5",
        "candidate_fit_cutoffs_utc": {
            key: value.isoformat().replace("+00:00", "Z") for key, value in cutoffs.items()
        },
        "evaluation_cutoff_utc": evaluation_cutoff.isoformat().replace("+00:00", "Z"),
        "candidate_results": results,
        "common_holdout_rows": common_rows,
    }
    encoded = json.dumps(evidence_payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    fingerprint = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return {
        **evidence_payload,
        "common_holdout_fingerprint": fingerprint,
        "descriptive_order_by_log_loss_then_brier": [item["candidate_id"] for item in ranked],
        "status": "paired_common_holdout_comparison_only",
        "promotion_eligible": False,
        "champion_selected": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "All candidates are scored on the same fixture IDs, labels, chronology and feature-evidence fingerprints.",
            "The caller must supply probabilities from frozen candidates and a genuinely untouched common holdout.",
            "Feature evidence fingerprints do not authenticate source provenance, completeness or licensing.",
            "The descriptive metric ordering is not a significance test, robust champion selection, or profitability claim.",
            "No candidate is fitted, calibrated, tuned, promoted, or authorized by this comparison.",
        ],
    }

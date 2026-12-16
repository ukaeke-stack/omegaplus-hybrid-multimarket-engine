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
import random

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
    bootstrap_resamples: int = 2000,
    bootstrap_seed: int = 1729,
    bootstrap_block_length: int | None = None,
    confidence_level: float = 0.95,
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

    if isinstance(bootstrap_resamples, bool) or not isinstance(bootstrap_resamples, int) or not 200 <= bootstrap_resamples <= 10000:
        raise ValueError("bootstrap_resamples must be an integer from 200 to 10000")
    if isinstance(bootstrap_seed, bool) or not isinstance(bootstrap_seed, int):
        raise ValueError("bootstrap_seed must be an integer")
    if isinstance(confidence_level, bool) or not isinstance(confidence_level, (int, float)) or not math.isfinite(float(confidence_level)) or not 0.80 <= confidence_level <= 0.99:
        raise ValueError("confidence_level must be between 0.80 and 0.99")
    block_length = max(2, round(len(rows) ** (1.0 / 3.0))) if bootstrap_block_length is None else bootstrap_block_length
    if isinstance(block_length, bool) or not isinstance(block_length, int) or not 2 <= block_length <= len(rows):
        raise ValueError("bootstrap_block_length must be an integer from 2 through the holdout size")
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
    # Paired moving-block bootstrap resamples contiguous chronological blocks,
    # preserving local time dependence and pairing across candidates. Negative
    # deltas favour the compared candidate.
    baseline_id = ids[0]
    epsilon = 1e-15
    per_fixture_losses = {}
    for candidate_id in ids:
        candidate_losses = []
        for label, probability in zip(labels, probabilities[candidate_id], strict=True):
            clipped = min(1.0 - epsilon, max(epsilon, probability))
            log_loss = -(label * math.log(clipped) + (1 - label) * math.log(1 - clipped))
            brier = (probability - label) ** 2
            candidate_losses.append((log_loss, brier))
        per_fixture_losses[candidate_id] = candidate_losses

    rng = random.Random(bootstrap_seed)
    alpha_tail = (1.0 - float(confidence_level)) / 2.0
    pairwise_uncertainty = []
    sample_size = len(labels)
    for candidate_id in ids[1:]:
        log_deltas = [
            per_fixture_losses[candidate_id][i][0] - per_fixture_losses[baseline_id][i][0]
            for i in range(sample_size)
        ]
        brier_deltas = [
            per_fixture_losses[candidate_id][i][1] - per_fixture_losses[baseline_id][i][1]
            for i in range(sample_size)
        ]
        log_samples, brier_samples = [], []
        for _ in range(bootstrap_resamples):
            indices = []
            while len(indices) < sample_size:
                start = rng.randrange(sample_size - block_length + 1)
                indices.extend(range(start, start + block_length))
            indices = indices[:sample_size]
            log_samples.append(sum(log_deltas[i] for i in indices) / sample_size)
            brier_samples.append(sum(brier_deltas[i] for i in indices) / sample_size)
        log_samples.sort()
        brier_samples.sort()
        lower_index = int(alpha_tail * (bootstrap_resamples - 1))
        upper_index = int((1.0 - alpha_tail) * (bootstrap_resamples - 1))
        pairwise_uncertainty.append({
            "candidate_id": candidate_id,
            "baseline_candidate_id": baseline_id,
            "delta_convention": "candidate_minus_baseline; negative favours candidate",
            "mean_log_loss_delta": sum(log_deltas) / sample_size,
            "log_loss_delta_interval": [log_samples[lower_index], log_samples[upper_index]],
            "mean_brier_score_delta": sum(brier_deltas) / sample_size,
            "brier_score_delta_interval": [brier_samples[lower_index], brier_samples[upper_index]],
            "confidence_level": float(confidence_level),
        })

    evidence_payload = {
        "schema": "omegaplus-over25-common-holdout-comparison-v1",
        "market_scope": "over_2_5",
        "candidate_fit_cutoffs_utc": {
            key: value.isoformat().replace("+00:00", "Z") for key, value in cutoffs.items()
        },
        "evaluation_cutoff_utc": evaluation_cutoff.isoformat().replace("+00:00", "Z"),
        "candidate_results": results,
        "paired_bootstrap_uncertainty_vs_first_candidate": pairwise_uncertainty,
        "bootstrap": {"method": "paired_moving_block", "resamples": bootstrap_resamples, "seed": bootstrap_seed, "block_length": block_length, "confidence_level": float(confidence_level)},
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
            "Paired moving-block bootstrap intervals preserve local chronological dependence but remain sensitive to block-length choice and non-stationarity; they are not proof of prospective stability, statistical superiority, or profitability.",
            "No candidate is fitted, calibrated, tuned, promoted, or authorized by this comparison.",
        ],
    }

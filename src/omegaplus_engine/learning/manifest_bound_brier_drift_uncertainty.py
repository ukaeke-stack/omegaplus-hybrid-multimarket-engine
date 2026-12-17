"""Bootstrap uncertainty for manifest-bound Over 2.5 calibration Brier drift.

The interval resamples fixtures independently within each chronological window.
It is descriptive and does not establish independence of fixtures, significance,
source authenticity, holdout custody, or forecasting authority.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import math
import random

from .manifest_bound_calibration_drift import (
    evaluate_manifest_bound_over25_calibration_drift,
)
from .dataset_provenance import verify_dataset_manifest


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _quantile(values: list[float], probability: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def _losses(manifest: Mapping, predictions: Sequence[Mapping]) -> list[float]:
    verify_dataset_manifest(manifest)
    targets = {row["fixture_id"]: row["target"] for row in manifest["rows"]}
    by_id = {}
    for index, row in enumerate(predictions):
        if not isinstance(row, Mapping) or set(row) != {"fixture_id", "probability"}:
            raise ValueError(f"prediction {index} does not match the exact calibration schema")
        fixture_id = row["fixture_id"]
        if not isinstance(fixture_id, str) or fixture_id.strip() != fixture_id or not fixture_id:
            raise ValueError(f"prediction {index} has an invalid fixture_id")
        if fixture_id in by_id:
            raise ValueError(f"duplicate prediction fixture_id: {fixture_id}")
        if fixture_id not in targets:
            raise ValueError(f"prediction fixture {fixture_id} is not in the holdout manifest")
        probability = row["probability"]
        if isinstance(probability, bool) or not isinstance(probability, (int, float)):
            raise ValueError(f"prediction {index}.probability must be a finite probability")
        probability = float(probability)
        if not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError(f"prediction {index}.probability must be a finite probability")
        target = targets[fixture_id]
        if type(target) is not int or target not in (0, 1):
            raise ValueError("holdout targets must be integer 0 or 1 for Over 2.5")
        by_id[fixture_id] = (probability - target) ** 2
    if set(by_id) != set(targets):
        raise ValueError("predictions do not cover the complete holdout manifest")
    return [by_id[key] for key in sorted(by_id)]


def evaluate_manifest_bound_over25_brier_drift_uncertainty(
    earlier_manifest: Mapping,
    earlier_predictions: Sequence[Mapping],
    later_manifest: Mapping,
    later_predictions: Sequence[Mapping],
    *,
    minimum_sample_size: int = 100,
    bin_count: int = 10,
    bootstrap_replicates: int = 5000,
) -> dict:
    """Estimate a percentile interval for later-minus-earlier Brier drift."""
    if (isinstance(bootstrap_replicates, bool)
            or not isinstance(bootstrap_replicates, int)
            or bootstrap_replicates < 1000):
        raise ValueError("bootstrap_replicates must be an integer of at least 1000")

    base = evaluate_manifest_bound_over25_calibration_drift(
        earlier_manifest, earlier_predictions,
        later_manifest, later_predictions,
        minimum_sample_size=minimum_sample_size, bin_count=bin_count,
    )
    earlier_losses = _losses(earlier_manifest, earlier_predictions)
    later_losses = _losses(later_manifest, later_predictions)
    earlier_mean = sum(earlier_losses) / len(earlier_losses)
    later_mean = sum(later_losses) / len(later_losses)
    observed_delta = later_mean - earlier_mean

    seed_payload = {
        "earlier_manifest_fingerprint": earlier_manifest["manifest_fingerprint"],
        "later_manifest_fingerprint": later_manifest["manifest_fingerprint"],
        "earlier_losses": earlier_losses,
        "later_losses": later_losses,
        "bootstrap_replicates": bootstrap_replicates,
    }
    seed = hashlib.sha256(_canonical(seed_payload).encode("utf-8")).hexdigest()
    rng = random.Random(int(seed[:16], 16))
    n_early, n_late = len(earlier_losses), len(later_losses)
    deltas = []
    for _ in range(bootstrap_replicates):
        early = sum(earlier_losses[rng.randrange(n_early)] for _ in range(n_early)) / n_early
        late = sum(later_losses[rng.randrange(n_late)] for _ in range(n_late)) / n_late
        deltas.append(late - early)

    interval = {
        "confidence_level": 0.95,
        "method": "independent_within_window_fixture_percentile_bootstrap",
        "lower": _quantile(deltas, 0.025),
        "upper": _quantile(deltas, 0.975),
    }
    payload = {
        "report_schema": "omegaplus-manifest-bound-over25-brier-drift-uncertainty-v1",
        "market": "over_2_5_total_match_goals",
        "earlier_manifest_fingerprint": earlier_manifest["manifest_fingerprint"],
        "later_manifest_fingerprint": later_manifest["manifest_fingerprint"],
        "earlier_brier_score": earlier_mean,
        "later_brier_score": later_mean,
        "later_minus_earlier_brier": observed_delta,
        "bootstrap_interval": interval,
        "bootstrap_replicates": bootstrap_replicates,
        "resampling_seed": seed[:16],
        "chronological_manifest_validation": True,
        "independent_fixture_resampling_assumed": True,
        "cross_fixture_dependence_accounted_for": False,
        "drift_significance_tested": False,
        "holdout_custody_verified": False,
        "source_authenticity_verified": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "research_only": True,
        "base_drift_report_fingerprint": base["report_fingerprint"],
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return {**payload, "report_fingerprint": fingerprint}

"""Independently score paired Over 2.5 predictions against a verified holdout manifest.

The evaluator computes per-fixture Brier losses, a paired bootstrap interval,
and a one-sided paired sign-flip permutation test. It is research-only and
cannot access providers, train models, select champions, or enable forecasting.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import math
import random

from .dataset_provenance import verify_dataset_manifest

_SCHEMA = "omegaplus-paired-holdout-evaluation-v1"
_LABEL_SCHEMA = "full_time_goals_v1"
_METRIC = "brier_score_over_2_5"
_METHOD = "paired_bootstrap_percentile_and_sign_flip_permutation_v1"


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def _sha256(value, field):
    if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
        raise ValueError(f"{field} must be a lowercase SHA-256 fingerprint")
    return value


def _probability(value, field):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be a finite probability")
    value = float(value)
    if not 0.0 <= value <= 1.0:
        raise ValueError(f"{field} must be between zero and one")
    return value


def _quantile(values, probability):
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def evaluate_paired_over25_holdout(
    holdout_manifest: Mapping,
    predictions: Sequence[Mapping],
    *,
    preregistration_fingerprint: str,
    baseline_model_fingerprint: str,
    candidate_model_fingerprint: str,
    minimum_sample_size: int = 100,
    bootstrap_iterations: int = 10000,
    permutation_iterations: int = 20000,
) -> dict:
    """Compute paired Brier-score improvement from one prediction per holdout fixture.

    The target in the verified manifest is full-time total goals. The binary
    outcome is 1 when goals > 2, otherwise 0. Positive improvement means the
    candidate has lower Brier loss than the baseline.
    """
    if not isinstance(holdout_manifest, Mapping) or not verify_dataset_manifest(holdout_manifest):
        raise ValueError("holdout manifest is invalid")
    metadata = holdout_manifest["metadata"]
    if metadata["dataset_role"] != "holdout":
        raise ValueError("dataset manifest must have dataset_role=holdout")
    if metadata["label_schema"] != _LABEL_SCHEMA:
        raise ValueError(f"label_schema must be {_LABEL_SCHEMA}")
    preregistration_fingerprint = _sha256(preregistration_fingerprint, "preregistration_fingerprint")
    baseline_model_fingerprint = _sha256(baseline_model_fingerprint, "baseline_model_fingerprint")
    candidate_model_fingerprint = _sha256(candidate_model_fingerprint, "candidate_model_fingerprint")
    if baseline_model_fingerprint == candidate_model_fingerprint:
        raise ValueError("baseline and candidate model fingerprints must differ")
    for field, value in (("minimum_sample_size", minimum_sample_size),
                         ("bootstrap_iterations", bootstrap_iterations),
                         ("permutation_iterations", permutation_iterations)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{field} must be a positive integer")
    if bootstrap_iterations < 1000 or permutation_iterations < 1000:
        raise ValueError("bootstrap and permutation iterations must each be at least 1000")
    if not isinstance(predictions, Sequence) or isinstance(predictions, (str, bytes)):
        raise ValueError("predictions must be a sequence")

    targets = {}
    for row in holdout_manifest["rows"]:
        goals = row["target"]
        if isinstance(goals, bool) or not isinstance(goals, (int, float)) or not math.isfinite(float(goals)) or goals < 0:
            raise ValueError(f"fixture {row['fixture_id']} target must be finite non-negative total goals")
        targets[row["fixture_id"]] = int(goals > 2)

    prediction_by_fixture = {}
    for index, raw in enumerate(predictions):
        if not isinstance(raw, Mapping) or set(raw) != {"fixture_id", "baseline_probability", "candidate_probability"}:
            raise ValueError(f"prediction {index} does not match the exact prediction schema")
        fixture_id = raw["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"prediction {index} fixture_id must be non-empty")
        if fixture_id in prediction_by_fixture:
            raise ValueError(f"duplicate prediction for fixture {fixture_id}")
        prediction_by_fixture[fixture_id] = (
            _probability(raw["baseline_probability"], f"{fixture_id}.baseline_probability"),
            _probability(raw["candidate_probability"], f"{fixture_id}.candidate_probability"),
        )

    expected_ids = set(targets)
    actual_ids = set(prediction_by_fixture)
    if actual_ids != expected_ids:
        missing = len(expected_ids - actual_ids)
        unexpected = len(actual_ids - expected_ids)
        raise ValueError(f"prediction fixture coverage mismatch: {missing} missing, {unexpected} unexpected")
    fixture_ids = sorted(expected_ids)
    if len(fixture_ids) < minimum_sample_size:
        raise ValueError("holdout sample is below minimum_sample_size")

    deltas = []
    baseline_losses = []
    candidate_losses = []
    for fixture_id in fixture_ids:
        outcome = targets[fixture_id]
        baseline_probability, candidate_probability = prediction_by_fixture[fixture_id]
        baseline_loss = (baseline_probability - outcome) ** 2
        candidate_loss = (candidate_probability - outcome) ** 2
        baseline_losses.append(baseline_loss)
        candidate_losses.append(candidate_loss)
        deltas.append(baseline_loss - candidate_loss)

    n = len(deltas)
    observed = math.fsum(deltas) / n
    seed_material = {
        "holdout_manifest_fingerprint": holdout_manifest["manifest_fingerprint"],
        "preregistration_fingerprint": preregistration_fingerprint,
        "baseline_model_fingerprint": baseline_model_fingerprint,
        "candidate_model_fingerprint": candidate_model_fingerprint,
        "predictions": [
            {"fixture_id": fixture_id,
             "baseline_probability": prediction_by_fixture[fixture_id][0],
             "candidate_probability": prediction_by_fixture[fixture_id][1]}
            for fixture_id in fixture_ids
        ],
        "method": _METHOD,
        "bootstrap_iterations": bootstrap_iterations,
        "permutation_iterations": permutation_iterations,
    }
    seed = int(hashlib.sha256(_canonical(seed_material).encode()).hexdigest()[:16], 16)
    rng = random.Random(seed)

    bootstrap_means = []
    for _ in range(bootstrap_iterations):
        bootstrap_means.append(math.fsum(deltas[rng.randrange(n)] for _ in range(n)) / n)
    confidence_lower = _quantile(bootstrap_means, 0.05)
    confidence_upper = _quantile(bootstrap_means, 0.95)

    extreme = 0
    for _ in range(permutation_iterations):
        permuted = math.fsum(value if rng.getrandbits(1) else -value for value in deltas) / n
        if permuted >= observed - 1e-15:
            extreme += 1
    p_value = (extreme + 1) / (permutation_iterations + 1)

    passed = (
        n >= minimum_sample_size
        and observed > 0.0
        and confidence_lower > 0.0
        and p_value <= 0.05
    )
    payload = {
        "schema": _SCHEMA,
        "metric": _METRIC,
        "method": _METHOD,
        "market": "over_2_5_full_time_goals",
        "holdout_manifest_fingerprint": holdout_manifest["manifest_fingerprint"],
        "preregistration_fingerprint": preregistration_fingerprint,
        "baseline_model_fingerprint": baseline_model_fingerprint,
        "candidate_model_fingerprint": candidate_model_fingerprint,
        "paired_sample_size": n,
        "baseline_brier_score": math.fsum(baseline_losses) / n,
        "candidate_brier_score": math.fsum(candidate_losses) / n,
        "observed_improvement": observed,
        "confidence_level": 0.90,
        "paired_bootstrap_interval_lower": confidence_lower,
        "paired_bootstrap_interval_upper": confidence_upper,
        "paired_permutation_p_value_one_sided": p_value,
        "bootstrap_iterations": bootstrap_iterations,
        "permutation_iterations": permutation_iterations,
        "random_seed_fingerprint": hashlib.sha256(str(seed).encode()).hexdigest(),
        "fixture_coverage_exact": True,
        "validation_passed": passed,
        "research_only": True,
        "model_fit_executed": False,
        "holdout_rows_accessed": False,
        "champion_selection_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "The manifest and prediction records are caller-supplied; this evaluator does not authenticate providers, licenses, or source truth.",
            "The bootstrap interval and sign-flip test assume fixtures are exchangeable independent paired units; dependence by league, team, or time may invalidate nominal uncertainty.",
            "The one-sided test is appropriate only when candidate superiority was preregistered before holdout evaluation.",
            "A passing result is research evidence only and does not authorize champion selection, forecasting, or deployment.",
        ],
    }
    fingerprint = hashlib.sha256(_canonical(payload).encode()).hexdigest()
    return {
        **payload,
        "report_id": "pairedholdout_" + fingerprint[:24],
        "report_fingerprint": fingerprint,
    }

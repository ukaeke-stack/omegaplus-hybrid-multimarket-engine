"""Paired independent-benchmark validation for Over 2.5 forecasts.

This evaluator requires caller-supplied chronological holdout records and
explicit benchmark/settlement provenance. It does not authenticate sources,
prove holdout custody, or authorize model promotion.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import hashlib
import json
import math
import random

_SCHEMA = "omegaplus-over25-independent-benchmark-v1"


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False)


def _probability(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite probability")
    number = float(value)
    if not math.isfinite(number) or not 0.0 < number < 1.0:
        raise ValueError(f"{field} must be strictly between zero and one")
    return number


def _losses(probability: float, target: int) -> tuple[float, float]:
    brier = (probability - target) ** 2
    log_loss = -(target * math.log(probability)
                 + (1 - target) * math.log1p(-probability))
    return brier, log_loss


def evaluate_over25_independent_benchmark(
    rows: Sequence[Mapping],
    *,
    benchmark_id: str,
    benchmark_version: str,
    benchmark_definition: str,
    benchmark_source: str,
    minimum_sample_size: int = 100,
    bootstrap_replicates: int = 2000,
    random_seed: int = 20261218,
) -> dict[str, object]:
    """Compare candidate and frozen benchmark on identical chronological fixtures.

    Negative candidate-minus-benchmark Brier delta favors the candidate.
    Percentile bootstrap resamples paired fixture-level Brier-loss differences.
    """
    metadata = {
        "benchmark_id": benchmark_id,
        "benchmark_version": benchmark_version,
        "benchmark_definition": benchmark_definition,
        "benchmark_source": benchmark_source,
    }
    for name, value in metadata.items():
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be a non-empty string")
    if (isinstance(minimum_sample_size, bool)
            or not isinstance(minimum_sample_size, int)
            or minimum_sample_size < 2):
        raise ValueError("minimum_sample_size must be an integer of at least two")
    if (isinstance(bootstrap_replicates, bool)
            or not isinstance(bootstrap_replicates, int)
            or not 200 <= bootstrap_replicates <= 50000):
        raise ValueError("bootstrap_replicates must be an integer from 200 through 50000")
    if isinstance(random_seed, bool) or not isinstance(random_seed, int):
        raise ValueError("random_seed must be an integer")
    if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
        raise ValueError("rows must be a non-empty chronological sequence")

    expected = {
        "fixture_id", "kickoff_at", "target_over_2_5",
        "candidate_probability", "benchmark_probability", "settlement_source",
    }
    normalized = []
    seen = set()
    previous_time = None
    for index, raw in enumerate(rows):
        if not isinstance(raw, Mapping) or set(raw) != expected:
            raise ValueError(f"row {index} does not match the exact benchmark schema")
        fixture_id = raw["fixture_id"]
        if not isinstance(fixture_id, str) or not fixture_id.strip():
            raise ValueError(f"rows[{index}].fixture_id must be non-empty")
        fixture_id = fixture_id.strip()
        if fixture_id in seen:
            raise ValueError(f"duplicate fixture_id: {fixture_id}")
        seen.add(fixture_id)

        kickoff_raw = raw["kickoff_at"]
        if not isinstance(kickoff_raw, str) or not kickoff_raw.strip():
            raise ValueError(f"rows[{index}].kickoff_at must be an ISO-8601 timestamp")
        try:
            kickoff = datetime.fromisoformat(kickoff_raw.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError(f"rows[{index}].kickoff_at is invalid") from exc
        if kickoff.tzinfo is None or kickoff.utcoffset() is None:
            raise ValueError(f"rows[{index}].kickoff_at must include a timezone")
        if previous_time is not None and kickoff <= previous_time:
            raise ValueError("rows must be strictly chronological by kickoff_at")
        previous_time = kickoff

        target = raw["target_over_2_5"]
        if type(target) is not int or target not in (0, 1):
            raise ValueError(f"rows[{index}].target_over_2_5 must be integer 0 or 1")
        settlement_source = raw["settlement_source"]
        if not isinstance(settlement_source, str) or not settlement_source.strip():
            raise ValueError(f"rows[{index}].settlement_source must be non-empty")
        normalized.append({
            "fixture_id": fixture_id,
            "kickoff_at": kickoff.isoformat(),
            "target_over_2_5": target,
            "candidate_probability": _probability(
                raw["candidate_probability"], f"rows[{index}].candidate_probability"),
            "benchmark_probability": _probability(
                raw["benchmark_probability"], f"rows[{index}].benchmark_probability"),
            "settlement_source": settlement_source.strip(),
        })

    n = len(normalized)
    if n < minimum_sample_size:
        raise ValueError("sample is below minimum_sample_size")
    positives = sum(row["target_over_2_5"] for row in normalized)
    if positives == 0 or positives == n:
        raise ValueError("benchmark sample must contain both target classes")

    candidate_brier = []
    benchmark_brier = []
    candidate_log = []
    benchmark_log = []
    for row in normalized:
        cb, cl = _losses(row["candidate_probability"], row["target_over_2_5"])
        bb, bl = _losses(row["benchmark_probability"], row["target_over_2_5"])
        candidate_brier.append(cb)
        benchmark_brier.append(bb)
        candidate_log.append(cl)
        benchmark_log.append(bl)

    paired_deltas = [c - b for c, b in zip(candidate_brier, benchmark_brier)]
    mean_delta = sum(paired_deltas) / n
    rng = random.Random(random_seed)
    bootstrap_means = []
    for _ in range(bootstrap_replicates):
        bootstrap_means.append(
            sum(paired_deltas[rng.randrange(n)] for _ in range(n)) / n
        )
    bootstrap_means.sort()
    lower_index = max(0, math.ceil(0.025 * bootstrap_replicates) - 1)
    upper_index = max(0, math.ceil(0.975 * bootstrap_replicates) - 1)
    candidate_mean = sum(candidate_brier) / n
    benchmark_mean = sum(benchmark_brier) / n
    report = {
        "report_schema": _SCHEMA,
        "market": "over_2_5_total_match_goals",
        "benchmark": metadata,
        "sample_size": n,
        "positive_rate": positives / n,
        "chronological_order_verified_from_input": True,
        "fixture_ids_fingerprint": hashlib.sha256(_canonical([
            row["fixture_id"] for row in normalized
        ]).encode("utf-8")).hexdigest(),
        "input_fingerprint": hashlib.sha256(_canonical({
            "schema": _SCHEMA, "metadata": metadata, "rows": normalized
        }).encode("utf-8")).hexdigest(),
        "candidate": {
            "mean_brier_score": candidate_mean,
            "mean_log_loss": sum(candidate_log) / n,
        },
        "benchmark_metrics": {
            "mean_brier_score": benchmark_mean,
            "mean_log_loss": sum(benchmark_log) / n,
        },
        "candidate_minus_benchmark_brier_delta": mean_delta,
        "paired_brier_bootstrap_95pct_interval": {
            "lower": bootstrap_means[lower_index],
            "upper": bootstrap_means[upper_index],
            "replicates": bootstrap_replicates,
            "random_seed": random_seed,
            "method": "paired_fixture_resampling_percentile",
        },
        "candidate_brier_better": candidate_mean < benchmark_mean,
        "settlement_sources": sorted({row["settlement_source"] for row in normalized}),
        "source_authenticity_verified": False,
        "holdout_custody_verified": False,
        "benchmark_independence_verified": False,
        "leakage_checks_passed": False,
        "status": "diagnostic_only",
        "forecasting_authorized": False,
        "production_authorized": False,
    }
    report["report_fingerprint"] = hashlib.sha256(
        _canonical(report).encode("utf-8")
    ).hexdigest()
    return report

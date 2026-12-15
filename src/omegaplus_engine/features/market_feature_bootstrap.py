"""Bootstrap sampling-uncertainty audit for training-only market feature relevance."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import math
import random
from typing import Any

from omegaplus_engine.features.market_feature_relevance import audit_market_feature_relevance
from omegaplus_engine.markets.catalog import get_market


def _fingerprint(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _quantile(values: list[float], probability: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * probability
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return round(ordered[lower], 8)
    weight = position - lower
    return round(ordered[lower] * (1 - weight) + ordered[upper] * weight, 8)


def audit_market_feature_bootstrap(
    training_rows: Sequence[Mapping[str, Any]],
    *,
    market_ids: Sequence[str],
    n_resamples: int = 200,
    sample_fraction: float = 1.0,
    random_seed: int = 17,
    minimum_class_samples: int = 5,
    minimum_feature_samples: int = 10,
    top_k: int = 10,
    minimum_selection_frequency: float = 0.5,
) -> dict[str, Any]:
    """Estimate sampling uncertainty in per-market feature relevance rankings.

    Rows use {row_id, features: {name: finite-number|null},
    targets: {market_id: 0|1|null}}. Each market is resampled independently
    with replacement within each target class (stratified bootstrap). The
    class-specific draw sizes preserve the observed class counts, scaled by
    sample_fraction and rounded to the nearest integer, with at least one draw
    per observed class. Only training rows are accepted.

    Selection frequency means the fraction of all requested resamples in which
    a feature appears in the top_k ranking. Association summaries use resamples
    in which that feature has sufficient support and a defined association.
    Quantiles are descriptive bootstrap sampling intervals, not guarantees of
    population coverage or predictive performance.
    """
    if not isinstance(training_rows, Sequence) or isinstance(training_rows, (str, bytes)) or not training_rows:
        raise ValueError("training_rows must be a non-empty sequence")
    if not isinstance(market_ids, Sequence) or isinstance(market_ids, (str, bytes)) or not market_ids:
        raise ValueError("market_ids must be a non-empty sequence")
    if any(not isinstance(mid, str) or not mid.strip() for mid in market_ids):
        raise ValueError("market_ids must contain non-empty strings")
    if len(set(market_ids)) != len(market_ids):
        raise ValueError("market_ids must be unique")
    for market_id in market_ids:
        get_market(market_id)
    for name, value, minimum in (
        ("n_resamples", n_resamples, 2),
        ("random_seed", random_seed, 0),
        ("minimum_class_samples", minimum_class_samples, 2),
        ("minimum_feature_samples", minimum_feature_samples, 4),
        ("top_k", top_k, 1),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
            raise ValueError(f"{name} must be an integer >= {minimum}")
    if isinstance(sample_fraction, bool) or not isinstance(sample_fraction, (int, float)) or not math.isfinite(float(sample_fraction)) or not 0 < sample_fraction <= 1:
        raise ValueError("sample_fraction must be finite and in (0, 1]")
    if isinstance(minimum_selection_frequency, bool) or not isinstance(minimum_selection_frequency, (int, float)) or not math.isfinite(float(minimum_selection_frequency)) or not 0 <= minimum_selection_frequency <= 1:
        raise ValueError("minimum_selection_frequency must be between zero and one")

    # The relevance audit owns row, feature, target and finite-value validation.
    baseline = audit_market_feature_relevance(
        training_rows, market_ids=market_ids,
        minimum_class_samples=minimum_class_samples,
        minimum_feature_samples=minimum_feature_samples, top_k=1,
    )
    feature_names = sorted({
        name for row in training_rows for name in row["features"]
    })
    if not feature_names:
        raise ValueError("training rows contain no features")

    rng = random.Random(random_seed)
    market_results = []
    for market_id in sorted(market_ids):
        class_rows = {
            label: [row for row in training_rows if row["targets"].get(market_id) == label]
            for label in (0, 1)
        }
        if any(len(class_rows[label]) < minimum_class_samples for label in (0, 1)):
            raise ValueError(
                f"market {market_id} requires at least {minimum_class_samples} training rows in each target class"
            )
        draw_sizes = {
            label: max(1, int(math.floor(len(class_rows[label]) * float(sample_fraction) + 0.5)))
            for label in (0, 1)
        }
        undersized_classes = {
            str(label): draw_sizes[label]
            for label in (0, 1)
            if draw_sizes[label] < minimum_class_samples
        }
        if undersized_classes:
            raise ValueError(
                f"market {market_id} sample_fraction produces bootstrap class draws "
                f"below minimum_class_samples={minimum_class_samples}: {undersized_classes}"
            )
        selected_counts = {name: 0 for name in feature_names}
        coefficient_values = {name: [] for name in feature_names}
        rank_values = {name: [] for name in feature_names}
        positive_counts = {name: 0 for name in feature_names}
        negative_counts = {name: 0 for name in feature_names}
        valid_counts = {name: 0 for name in feature_names}
        resample_summaries = []

        for resample_index in range(n_resamples):
            sampled = []
            for label in (0, 1):
                source_rows = class_rows[label]
                for draw_index, row in enumerate(rng.choices(source_rows, k=draw_sizes[label])):
                    sampled.append({
                        "row_id": f"bootstrap-{market_id}-{resample_index}-{label}-{draw_index}",
                        "features": dict(row["features"]),
                        "targets": {market_id: label},
                    })
            report = audit_market_feature_relevance(
                sampled, market_ids=[market_id],
                minimum_class_samples=minimum_class_samples,
                minimum_feature_samples=minimum_feature_samples,
                top_k=len(feature_names),
            )["markets"][0]
            ranked = report["ranked_feature_associations"]
            ranks = {}
            for rank, item in enumerate(ranked, start=1):
                name = item["feature"]
                ranks[name] = rank
                valid_counts[name] += 1
                coefficient = float(item["point_biserial"])
                coefficient_values[name].append(coefficient)
                rank_values[name].append(float(rank))
                if coefficient > 0:
                    positive_counts[name] += 1
                elif coefficient < 0:
                    negative_counts[name] += 1
            for item in ranked[:top_k]:
                selected_counts[item["feature"]] += 1
            resample_summaries.append({
                "resample_index": resample_index,
                "sampled_class_counts": {"0": draw_sizes[0], "1": draw_sizes[1]},
                "ranked_feature_count": len(ranked),
                "top_feature": ranked[0]["feature"] if ranked else None,
            })

        features = []
        for name in feature_names:
            coefficients = coefficient_values[name]
            ranks = rank_values[name]
            valid = valid_counts[name]
            selection_frequency = selected_counts[name] / n_resamples
            features.append({
                "feature": name,
                "valid_association_resamples": valid,
                "association_support_rate": round(valid / n_resamples, 8),
                "top_k_selection_count": selected_counts[name],
                "top_k_selection_frequency": round(selection_frequency, 8),
                "meets_minimum_selection_frequency": selection_frequency >= float(minimum_selection_frequency),
                "association_mean": round(sum(coefficients) / valid, 8) if valid else None,
                "association_median": _quantile(coefficients, 0.5),
                "association_quantiles_2_5_97_5": [_quantile(coefficients, 0.025), _quantile(coefficients, 0.975)],
                "association_positive_frequency": round(positive_counts[name] / valid, 8) if valid else None,
                "association_negative_frequency": round(negative_counts[name] / valid, 8) if valid else None,
                "mean_rank_when_supported": round(sum(ranks) / valid, 4) if valid else None,
                "rank_quantiles_2_5_97_5": [_quantile(ranks, 0.025), _quantile(ranks, 0.975)],
            })
        features.sort(key=lambda item: (-item["top_k_selection_frequency"],
                                        -(item["association_mean"] is not None),
                                        item["feature"]))
        market_results.append({
            "market_id": market_id,
            "market_family": get_market(market_id).family,
            "original_training_class_counts": next(
                item["target_class_counts"] for item in baseline["markets"] if item["market_id"] == market_id
            ),
            "resample_count": n_resamples,
            "sampled_class_counts_per_resample": {"0": draw_sizes[0], "1": draw_sizes[1]},
            "features": features,
            "resample_diagnostics": resample_summaries,
            "interpretation": "bootstrap_sampling_uncertainty_not_temporal_stability_or_predictive_importance",
        })

    report = {
        "schema_version": "omegaplus-market-feature-bootstrap-v1",
        "training_row_count": len(training_rows),
        "feature_count": len(feature_names),
        "market_ids": sorted(market_ids),
        "configuration": {
            "n_resamples": n_resamples, "sample_fraction": float(sample_fraction),
            "random_seed": random_seed, "minimum_class_samples": minimum_class_samples,
            "minimum_feature_samples": minimum_feature_samples, "top_k": top_k,
            "minimum_selection_frequency": float(minimum_selection_frequency),
            "sampling": "stratified_with_replacement_within_each_binary_target_class",
        },
        "markets": market_results,
        "data_boundary": "training_partition_only",
        "held_out_data_used": False,
        "automatic_feature_selection": False,
        "feature_removal_authorized": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "limitations": [
            "Bootstrap estimates are conditional on the supplied training sample.",
            "Resampling does not remove dataset bias, temporal drift, leakage, or source-quality problems.",
            "Association quantiles are descriptive sampling intervals and are not predictive-performance confidence guarantees.",
            "Features with low support may have unstable or undefined associations.",
        ],
        "interpretation": "sampling_uncertainty_is_distinct_from_chronological_stability_and_configuration_sensitivity",
    }
    report["report_fingerprint"] = _fingerprint(report)
    return report

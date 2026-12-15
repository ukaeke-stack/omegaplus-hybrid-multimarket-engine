"""Training-only, market-specific feature relevance evidence for binary targets."""
from __future__ import annotations
from collections.abc import Mapping, Sequence
import hashlib
import json
import math
from typing import Any

from omegaplus_engine.markets.catalog import get_market


def _fingerprint(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _finite_number(value: object, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{field} must be finite numeric data or null")
    return float(value)


def _point_biserial(values: list[float], labels: list[int]) -> float | None:
    if len(set(labels)) != 2:
        return None
    mean_x = sum(values) / len(values)
    mean_y = sum(labels) / len(labels)
    dx = [value - mean_x for value in values]
    dy = [label - mean_y for label in labels]
    denom = math.sqrt(sum(v * v for v in dx) * sum(v * v for v in dy))
    return None if denom == 0 else sum(a * b for a, b in zip(dx, dy)) / denom


def audit_market_feature_relevance(
    training_rows: Sequence[Mapping[str, Any]],
    *,
    market_ids: Sequence[str] | None = None,
    minimum_class_samples: int = 5,
    minimum_feature_samples: int = 10,
    top_k: int = 20,
) -> dict[str, Any]:
    """Rank numeric feature associations independently for each binary market target.

    Row schema: {row_id, features: {feature: number|null},
                 targets: {market_id: 0|1|null}}.
    Only training rows are accepted. Associations are descriptive point-biserial
    correlations, not causal effects, calibrated importance, or model scores.
    """
    for name, value in (("minimum_class_samples", minimum_class_samples),
                        ("minimum_feature_samples", minimum_feature_samples),
                        ("top_k", top_k)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    if minimum_class_samples < 2 or minimum_feature_samples < 4 or top_k < 1:
        raise ValueError("class samples must be >=2, feature samples >=4, and top_k >=1")
    if not isinstance(training_rows, Sequence) or isinstance(training_rows, (str, bytes)) or not training_rows:
        raise ValueError("training_rows must be a non-empty sequence")

    ids: set[str] = set()
    features_seen: set[str] = set()
    observed_markets: set[str] = set()
    normalized = []
    for index, row in enumerate(training_rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"training_rows[{index}] must be an object")
        row_id = row.get("row_id")
        if not isinstance(row_id, str) or not row_id.strip() or row_id in ids:
            raise ValueError(f"training_rows[{index}].row_id must be unique and non-empty")
        ids.add(row_id)
        features, targets = row.get("features"), row.get("targets")
        if not isinstance(features, Mapping) or not isinstance(targets, Mapping):
            raise ValueError(f"training_rows[{index}] requires features and targets objects")
        feature_values = {}
        for name, value in features.items():
            if not isinstance(name, str) or not name.strip():
                raise ValueError("feature names must be non-empty strings")
            features_seen.add(name)
            feature_values[name] = _finite_number(value, f"training_rows[{index}].features.{name}")
        target_values = {}
        for market_id, value in targets.items():
            if not isinstance(market_id, str) or not market_id.strip():
                raise ValueError("target market identifiers must be non-empty strings")
            get_market(market_id)
            observed_markets.add(market_id)
            if value is not None and (isinstance(value, bool) or value not in (0, 1)):
                raise ValueError(f"target {market_id} must be binary 0, 1, or null")
            target_values[market_id] = value
        normalized.append({"features": feature_values, "targets": target_values})

    selected_markets = sorted(observed_markets if market_ids is None else set(market_ids))
    if not selected_markets:
        raise ValueError("no market targets supplied")
    for market_id in selected_markets:
        if not isinstance(market_id, str):
            raise ValueError("market_ids must contain strings")
        get_market(market_id)
        if market_id not in observed_markets:
            raise ValueError(f"market {market_id} has no target values in training rows")

    per_market = []
    for market_id in selected_markets:
        labelled = [(row["features"], row["targets"].get(market_id)) for row in normalized
                    if row["targets"].get(market_id) is not None]
        labels = [int(target) for _, target in labelled]
        class_counts = {"0": labels.count(0), "1": labels.count(1)}
        feature_scores = []
        insufficient = []
        for feature in sorted(features_seen):
            pairs = [(features.get(feature), target) for features, target in labelled
                     if features.get(feature) is not None]
            if len(pairs) < minimum_feature_samples:
                insufficient.append({"feature": feature, "observed_samples": len(pairs),
                                     "reason": "below_minimum_feature_samples"})
                continue
            x = [float(value) for value, _ in pairs]
            y = [int(target) for _, target in pairs]
            counts = {"0": y.count(0), "1": y.count(1)}
            if min(counts.values()) < minimum_class_samples:
                insufficient.append({"feature": feature, "observed_samples": len(pairs),
                                     "class_counts": counts, "reason": "insufficient_class_support"})
                continue
            coefficient = _point_biserial(x, y)
            if coefficient is None:
                insufficient.append({"feature": feature, "observed_samples": len(pairs),
                                     "reason": "undefined_association_constant_feature_or_target"})
                continue
            feature_scores.append({"feature": feature, "observed_samples": len(pairs),
                                   "class_counts": counts, "point_biserial": round(coefficient, 8),
                                   "absolute_association": round(abs(coefficient), 8)})
        feature_scores.sort(key=lambda item: (-item["absolute_association"], item["feature"]))
        per_market.append({
            "market_id": market_id, "market_family": get_market(market_id).family,
            "labelled_training_rows": len(labelled), "target_class_counts": class_counts,
            "ranked_feature_associations": feature_scores[:top_k],
            "insufficient_evidence": insufficient,
            "interpretation": "descriptive_training_only_association_not_predictive_importance",
        })

    report = {
        "schema_version": "omegaplus-market-feature-relevance-v1",
        "training_row_count": len(normalized), "feature_count": len(features_seen),
        "markets": per_market,
        "data_boundary": "training_partition_only",
        "held_out_data_used": False,
        "feature_selection_automatic": False,
        "model_training_authorized": False, "model_evaluation_authorized": False,
        "forecasting_authorized": False, "production_authorized": False,
    }
    report["report_fingerprint"] = _fingerprint(report)
    return report

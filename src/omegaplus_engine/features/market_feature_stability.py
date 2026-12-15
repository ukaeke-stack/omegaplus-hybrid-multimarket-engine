"""Chronological stability audit for market-specific feature relevance."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
import hashlib
import json
from typing import Any

from omegaplus_engine.features.market_feature_relevance import audit_market_feature_relevance
from omegaplus_engine.markets.catalog import get_market


def _timestamp(value: object, field: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a timezone-aware ISO-8601 timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"{field} must include a timezone")
    return parsed


def _fingerprint(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def audit_market_feature_stability(
    windows: Sequence[Mapping[str, Any]],
    *,
    market_ids: Sequence[str],
    minimum_class_samples: int = 5,
    minimum_feature_samples: int = 10,
    top_k: int = 10,
    minimum_comparable_windows: int = 2,
) -> dict[str, Any]:
    """Compare descriptive feature rankings across ordered training-only windows.

    Each window is {window_id, start_time, end_time, rows}; rows use the
    market-feature-relevance training row schema. Window intervals are
    half-open [start_time, end_time), chronologically ordered and non-overlapping.
    """
    if not isinstance(windows, Sequence) or isinstance(windows, (str, bytes)) or len(windows) < 2:
        raise ValueError("windows must contain at least two chronological training windows")
    if not isinstance(market_ids, Sequence) or isinstance(market_ids, (str, bytes)) or not market_ids:
        raise ValueError("market_ids must be a non-empty sequence")
    if any(not isinstance(mid, str) or not mid.strip() for mid in market_ids):
        raise ValueError("market_ids must contain non-empty strings")
    if len(set(market_ids)) != len(market_ids):
        raise ValueError("market_ids must be unique")
    for market_id in market_ids:
        get_market(market_id)
    if isinstance(minimum_comparable_windows, bool) or not isinstance(minimum_comparable_windows, int) or not 2 <= minimum_comparable_windows <= len(windows):
        raise ValueError("minimum_comparable_windows must be between 2 and the window count")
    if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
        raise ValueError("top_k must be a positive integer")

    normalized = []
    seen_window_ids: set[str] = set()
    seen_row_ids: set[str] = set()
    previous_end = None
    for index, window in enumerate(windows):
        prefix = f"windows[{index}]"
        if not isinstance(window, Mapping):
            raise ValueError(f"{prefix} must be an object")
        window_id = window.get("window_id")
        if not isinstance(window_id, str) or not window_id.strip() or window_id in seen_window_ids:
            raise ValueError(f"{prefix}.window_id must be unique and non-empty")
        seen_window_ids.add(window_id)
        start = _timestamp(window.get("start_time"), f"{prefix}.start_time")
        end = _timestamp(window.get("end_time"), f"{prefix}.end_time")
        if start >= end:
            raise ValueError(f"{prefix} start_time must precede end_time")
        if previous_end is not None and start < previous_end:
            raise ValueError("training windows must be chronological and non-overlapping")
        previous_end = end
        rows = window.get("rows")
        if not isinstance(rows, Sequence) or isinstance(rows, (str, bytes)) or not rows:
            raise ValueError(f"{prefix}.rows must be a non-empty sequence")
        for row_index, row in enumerate(rows):
            if not isinstance(row, Mapping):
                raise ValueError(f"{prefix}.rows[{row_index}] must be an object")
            row_id = row.get("row_id")
            if not isinstance(row_id, str) or not row_id.strip() or row_id in seen_row_ids:
                raise ValueError("row_id values must be unique across all windows")
            seen_row_ids.add(row_id)
        normalized.append((window_id, start, end, rows))

    per_window = []
    indexed: dict[str, dict[str, list[dict[str, Any]]]] = {mid: {} for mid in market_ids}
    for window_id, start, end, rows in normalized:
        report = audit_market_feature_relevance(
            rows, market_ids=market_ids, minimum_class_samples=minimum_class_samples,
            minimum_feature_samples=minimum_feature_samples, top_k=top_k,
        )
        per_window.append({
            "window_id": window_id, "start_time": start.isoformat(), "end_time": end.isoformat(),
            "row_count": len(rows), "markets": report["markets"],
        })
        for market in report["markets"]:
            indexed[market["market_id"]][window_id] = market["ranked_feature_associations"]

    market_summaries = []
    for market_id in sorted(market_ids):
        feature_windows: dict[str, list[dict[str, Any]]] = {}
        for window_id, _, _, _ in normalized:
            for rank, item in enumerate(indexed[market_id][window_id], start=1):
                feature_windows.setdefault(item["feature"], []).append({
                    "window_id": window_id, "rank": rank,
                    "point_biserial": item["point_biserial"],
                })
        features = []
        for feature, observations in sorted(feature_windows.items()):
            signs = {1 if item["point_biserial"] > 0 else -1 for item in observations}
            ranks = [item["rank"] for item in observations]
            features.append({
                "feature": feature,
                "supported_window_count": len(observations),
                "support_coverage": round(len(observations) / len(windows), 8),
                "window_observations": observations,
                "mean_rank": round(sum(ranks) / len(ranks), 4),
                "rank_range": [min(ranks), max(ranks)],
                "association_sign_stable": len(signs) == 1 and len(observations) == len(windows),
                "association_signs_observed": sorted(signs),
                "stability_assessment": (
                    "comparable_all_windows" if len(observations) == len(windows)
                    else "incomplete_window_support"
                ),
            })
        pairwise = []
        for i, left in enumerate(normalized):
            left_id = left[0]
            left_ranked = {item["feature"]: item["rank"] for item in feature_windows.values() for item in []}
            left_items = {item["feature"]: rank for rank, item in enumerate(indexed[market_id][left_id], start=1)}
            for right in normalized[i + 1:]:
                right_items = {item["feature"]: rank for rank, item in enumerate(indexed[market_id][right[0]], start=1)}
                common = sorted(set(left_items) & set(right_items))
                union = set(left_items) | set(right_items)
                intersection_top = set(sorted(left_items, key=lambda f: (left_items[f], f))[:top_k]) & set(sorted(right_items, key=lambda f: (right_items[f], f))[:top_k])
                union_top = set(sorted(left_items, key=lambda f: (left_items[f], f))[:top_k]) | set(sorted(right_items, key=lambda f: (right_items[f], f))[:top_k])
                pairwise.append({
                    "left_window_id": left_id, "right_window_id": right[0],
                    "comparable_feature_count": len(common),
                    "top_k_jaccard": round(len(intersection_top) / len(union_top), 8) if union_top else None,
                    "rank_order_spearman": None,
                    "interpretation": "descriptive_overlap_only_not_predictive_performance",
                })
        market_summaries.append({
            "market_id": market_id, "market_family": get_market(market_id).family,
            "features": features, "pairwise_window_comparisons": pairwise,
        })

    report = {
        "schema_version": "omegaplus-market-feature-stability-v1",
        "window_count": len(windows), "window_order": [item[0] for item in normalized],
        "training_row_count": sum(len(item[3]) for item in normalized),
        "markets": market_summaries, "per_window_evidence": per_window,
        "minimum_comparable_windows": minimum_comparable_windows,
        "data_boundary": "chronological_training_partitions_only",
        "held_out_validation_or_test_data_used": False,
        "automatic_feature_selection": False, "feature_removal_authorized": False,
        "model_training_authorized": False, "model_evaluation_authorized": False,
        "forecasting_authorized": False, "production_authorized": False,
        "interpretation": "ranking_stability_is_descriptive_and_does_not_establish_predictive_value",
    }
    report["report_fingerprint"] = _fingerprint(report)
    return report

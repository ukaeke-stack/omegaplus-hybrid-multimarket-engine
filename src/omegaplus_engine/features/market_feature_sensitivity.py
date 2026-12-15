"""Sensitivity analysis for training-only market feature relevance rankings."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import hashlib
import json
import math
from typing import Any

from omegaplus_engine.features.market_feature_relevance import audit_market_feature_relevance
from omegaplus_engine.markets.catalog import get_market


def _fingerprint(value: object) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def audit_market_feature_sensitivity(
    training_rows: Sequence[Mapping[str, Any]],
    *,
    market_ids: Sequence[str],
    scenarios: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Compare relevance rankings under explicit support, missingness and top-k settings.

    Scenario schema:
      {scenario_id, minimum_class_samples, minimum_feature_samples,
       maximum_missing_rate, top_k}
    Missing rate is measured among rows with a non-null target for the market;
    absent feature keys and explicit nulls both count as missing. A scenario's
    missingness threshold is an eligibility filter applied after the underlying
    association audit. This function accepts training rows only.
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
    if not isinstance(scenarios, Sequence) or isinstance(scenarios, (str, bytes)) or len(scenarios) < 2:
        raise ValueError("scenarios must contain at least two configurations")

    normalized_scenarios = []
    seen_scenario_ids: set[str] = set()
    for index, scenario in enumerate(scenarios):
        prefix = f"scenarios[{index}]"
        if not isinstance(scenario, Mapping):
            raise ValueError(f"{prefix} must be an object")
        scenario_id = scenario.get("scenario_id")
        if not isinstance(scenario_id, str) or not scenario_id.strip() or scenario_id in seen_scenario_ids:
            raise ValueError(f"{prefix}.scenario_id must be unique and non-empty")
        seen_scenario_ids.add(scenario_id)
        values = {}
        for name, minimum in (("minimum_class_samples", 2), ("minimum_feature_samples", 4), ("top_k", 1)):
            value = scenario.get(name)
            if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
                raise ValueError(f"{prefix}.{name} must be an integer >= {minimum}")
            values[name] = value
        missing_rate = scenario.get("maximum_missing_rate")
        if isinstance(missing_rate, bool) or not isinstance(missing_rate, (int, float)) or not math.isfinite(float(missing_rate)) or not 0 <= missing_rate <= 1:
            raise ValueError(f"{prefix}.maximum_missing_rate must be between zero and one")
        values["maximum_missing_rate"] = float(missing_rate)
        normalized_scenarios.append((scenario_id, values))

    # Validate row identity, feature names and target market availability once.
    row_ids: set[str] = set()
    feature_names: set[str] = set()
    observed_markets: set[str] = set()
    for index, row in enumerate(training_rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"training_rows[{index}] must be an object")
        row_id = row.get("row_id")
        if not isinstance(row_id, str) or not row_id.strip() or row_id in row_ids:
            raise ValueError(f"training_rows[{index}].row_id must be unique and non-empty")
        row_ids.add(row_id)
        features, targets = row.get("features"), row.get("targets")
        if not isinstance(features, Mapping) or not isinstance(targets, Mapping):
            raise ValueError(f"training_rows[{index}] requires features and targets objects")
        for name in features:
            if not isinstance(name, str) or not name.strip():
                raise ValueError("feature names must be non-empty strings")
            feature_names.add(name)
        for market_id, target in targets.items():
            if not isinstance(market_id, str) or not market_id.strip():
                raise ValueError("target market identifiers must be non-empty strings")
            get_market(market_id)
            observed_markets.add(market_id)
            if target is not None and (isinstance(target, bool) or target not in (0, 1)):
                raise ValueError(f"target {market_id} must be binary 0, 1, or null")
    for market_id in market_ids:
        if market_id not in observed_markets:
            raise ValueError(f"market {market_id} has no target values in training rows")

    scenario_reports = []
    selected_by_market: dict[str, dict[str, set[str]]] = {mid: {} for mid in market_ids}
    for scenario_id, config in normalized_scenarios:
        base_report = audit_market_feature_relevance(
            training_rows,
            market_ids=market_ids,
            minimum_class_samples=config["minimum_class_samples"],
            minimum_feature_samples=config["minimum_feature_samples"],
            top_k=max(config["top_k"], len(feature_names)),
        )
        market_reports = []
        for market_report in base_report["markets"]:
            market_id = market_report["market_id"]
            labelled_rows = [row for row in training_rows if row["targets"].get(market_id) is not None]
            missingness = {}
            for feature in sorted(feature_names):
                observed = sum(
                    1 for row in labelled_rows
                    if row["features"].get(feature) is not None
                )
                missingness[feature] = 1.0 - observed / len(labelled_rows) if labelled_rows else 1.0
            eligible = {
                feature for feature, rate in missingness.items()
                if rate <= config["maximum_missing_rate"]
            }
            ranked = [
                item for item in market_report["ranked_feature_associations"]
                if item["feature"] in eligible
            ]
            ranked.sort(key=lambda item: (-item["absolute_association"], item["feature"]))
            selected = ranked[:config["top_k"]]
            selected_names = {item["feature"] for item in selected}
            selected_by_market[market_id][scenario_id] = selected_names
            market_reports.append({
                "market_id": market_id,
                "labelled_training_rows": len(labelled_rows),
                "missingness_by_feature": {
                    name: round(rate, 8) for name, rate in sorted(missingness.items())
                },
                "missingness_eligible_feature_count": len(eligible),
                "ranked_features": selected,
                "selected_feature_names": sorted(selected_names),
                "insufficient_evidence": market_report["insufficient_evidence"],
            })
        scenario_reports.append({
            "scenario_id": scenario_id,
            "configuration": config,
            "markets": market_reports,
        })

    comparisons = []
    for market_id in sorted(market_ids):
        ids = [item[0] for item in normalized_scenarios]
        for index, left_id in enumerate(ids):
            left = selected_by_market[market_id][left_id]
            for right_id in ids[index + 1:]:
                right = selected_by_market[market_id][right_id]
                union = left | right
                comparisons.append({
                    "market_id": market_id,
                    "left_scenario_id": left_id,
                    "right_scenario_id": right_id,
                    "shared_selected_features": sorted(left & right),
                    "features_only_in_left": sorted(left - right),
                    "features_only_in_right": sorted(right - left),
                    "selected_set_jaccard": round(len(left & right) / len(union), 8) if union else None,
                    "interpretation": "configuration_sensitivity_not_predictive_performance",
                })

    report = {
        "schema_version": "omegaplus-market-feature-sensitivity-v1",
        "training_row_count": len(training_rows),
        "feature_count": len(feature_names),
        "market_ids": sorted(market_ids),
        "scenario_count": len(scenario_reports),
        "scenarios": scenario_reports,
        "pairwise_scenario_comparisons": comparisons,
        "data_boundary": "training_partition_only",
        "held_out_data_used": False,
        "automatic_feature_selection": False,
        "feature_removal_authorized": False,
        "model_training_authorized": False,
        "model_evaluation_authorized": False,
        "forecasting_authorized": False,
        "production_authorized": False,
        "interpretation": "sensitivity_describes_dependence_on_audit_configuration_not_feature_predictive_value",
    }
    report["report_fingerprint"] = _fingerprint(report)
    return report

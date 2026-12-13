"""Per-market shadow monitoring aggregation.

The report scores only explicitly settled forecasts. Unsettled, voided and
unresolved records remain visible in coverage counts and never enter metrics.
This module does not approve markets or infer profitability.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

from omegaplus_engine.evaluation.metrics import multiclass_probability_metrics

_VALID_STATES = {"settled", "unsettled", "voided", "unresolved"}


def build_shadow_monitoring_report(
    records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Build reproducible metrics grouped by exact market ID and model version.

    Each record must contain market_id, model_version, outcomes,
    raw_probabilities, probabilities and settlement_status. Settled records
    additionally require winning_selection. Outcome universes must be identical
    within each market/model group; different markets are never pooled.
    """
    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = defaultdict(list)
    for index, record in enumerate(records):
        if not isinstance(record, Mapping):
            raise ValueError(f"record {index} must be a mapping")
        market_id = record.get("market_id")
        model_version = record.get("model_version")
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError(f"record {index} requires a non-empty market_id")
        if not isinstance(model_version, str) or not model_version.strip():
            raise ValueError(f"record {index} requires a non-empty model_version")
        state = record.get("settlement_status")
        if not isinstance(state, str) or state not in _VALID_STATES:
            raise ValueError(f"record {index} has an unsupported settlement_status")
        outcomes = record.get("outcomes")
        if (not isinstance(outcomes, (list, tuple)) or len(outcomes) < 2
                or any(not isinstance(item, str) or not item for item in outcomes)
                or len(set(outcomes)) != len(outcomes)):
            raise ValueError(f"record {index} requires at least two unique outcome labels")
        groups[(market_id, model_version)].append(record)

    reports = []
    for (market_id, model_version), group in sorted(groups.items()):
        labels = tuple(group[0]["outcomes"])
        if any(tuple(row["outcomes"]) != labels for row in group):
            raise ValueError(
                f"{market_id}/{model_version}: outcome universe or order changed within group"
            )
        settled = [row for row in group if row["settlement_status"] == "settled"]
        voided = sum(row["settlement_status"] == "voided" for row in group)
        unresolved = sum(row["settlement_status"] == "unresolved" for row in group)
        unsettled = sum(row["settlement_status"] == "unsettled" for row in group)

        raw_metrics = calibrated_metrics = None
        if settled:
            winners = [row.get("winning_selection") for row in settled]
            if any(winner not in labels for winner in winners):
                raise ValueError(f"{market_id}/{model_version}: settled winner is outside outcome universe")
            raw_metrics = multiclass_probability_metrics(
                winners, [row["raw_probabilities"] for row in settled], labels=labels
            )
            calibrated_metrics = multiclass_probability_metrics(
                winners, [row["probabilities"] for row in settled], labels=labels
            )

        reports.append({
            "market_id": market_id,
            "model_version": model_version,
            "outcomes": list(labels),
            "coverage": {
                "forecast_records": len(group),
                "settled_records": len(settled),
                "unsettled_records": unsettled,
                "voided_records": voided,
                "unresolved_records": unresolved,
                "scored_records": len(settled),
            },
            "raw_probability_metrics": raw_metrics,
            "calibrated_probability_metrics": calibrated_metrics,
        })

    return {
        "report_type": "prospective_shadow_monitoring",
        "production_approval": False,
        "market_groups": reports,
        "totals": {
            "forecast_records": len(records),
            "market_model_groups": len(reports),
            "settled_records": sum(item["coverage"]["settled_records"] for item in reports),
            "unsettled_records": sum(item["coverage"]["unsettled_records"] for item in reports),
            "voided_records": sum(item["coverage"]["voided_records"] for item in reports),
            "unresolved_records": sum(item["coverage"]["unresolved_records"] for item in reports),
        },
    }

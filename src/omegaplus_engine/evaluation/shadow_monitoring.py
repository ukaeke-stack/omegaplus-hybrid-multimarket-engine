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


def build_registry_shadow_monitoring_report(
    registry: Any, forecast_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Build a monitoring report with traceable forecast/quote/result evidence.

    The highest linked result revision is scored, so corrections supersede
    earlier settlement versions without mutating the forecast probabilities.
    Ledger contradictions are rejected; a settled lifecycle without a linked
    settlement remains unresolved.
    """
    if forecast_ids is None:
        ids = tuple(registry.list_forecast_ids())
    else:
        if isinstance(forecast_ids, (str, bytes)):
            raise ValueError("forecast_ids must be a sequence of forecast ID strings, not a string")
        ids = tuple(forecast_ids)
    if any(not isinstance(item, str) or not item.strip() for item in ids):
        raise ValueError("forecast_ids must contain non-empty strings")
    if len(set(ids)) != len(ids):
        raise ValueError("forecast_ids must not contain duplicates")

    records = []
    audit_records = []
    for forecast_id in ids:
        forecast = registry.get_forecast(forecast_id)
        settlements = tuple(registry.list_forecast_settlements(forecast_id))
        state = forecast["current_state"]
        winning_selection = None
        selected_settlement = None
        result_version = None
        quote_snapshot = None

        if settlements:
            result_versions = {
                row["result_version_id"]: row
                for row in registry.list_result_versions(forecast["fixture_id"])
            }
            candidates = []
            for settlement in settlements:
                version = result_versions.get(settlement["result_version_id"])
                if version is None:
                    raise ValueError(
                        f"{forecast_id}: settlement references an unknown result version"
                    )
                if not version["source_verified"]:
                    raise ValueError(
                        f"{forecast_id}: settlement references an unverified result version"
                    )
                if not settlement.get("quote_snapshot_id"):
                    raise ValueError(f"{forecast_id}: settlement is missing quote snapshot linkage")
                candidates.append((version["revision"], settlement["created_at_utc"],
                                   settlement["settlement_id"], settlement, version))
            _, _, _, selected_settlement, result_version = max(
                candidates, key=lambda item: (item[0], item[1], item[2])
            )
            snapshots = {
                row["snapshot_id"]: row
                for row in registry.list_quote_snapshots(forecast_id)
            }
            quote_snapshot = snapshots.get(selected_settlement["quote_snapshot_id"])
            if quote_snapshot is None:
                raise ValueError(
                    f"{forecast_id}: settlement references an unknown quote snapshot"
                )

        if state == "settled":
            if selected_settlement is not None:
                settlement_status = "settled"
                winning_selection = selected_settlement["winning_selection"]
            else:
                settlement_status = "unresolved"
        elif state == "voided":
            if settlements:
                raise ValueError(
                    f"{forecast_id}: voided lifecycle conflicts with settlement ledger records"
                )
            settlement_status = "voided"
        elif state in {"generated", "shadowed"}:
            if settlements:
                raise ValueError(
                    f"{forecast_id}: settlement ledger records conflict with non-settled lifecycle"
                )
            settlement_status = "unsettled"
        else:
            raise ValueError(f"{forecast_id}: unsupported registry lifecycle state {state!r}")

        records.append({
            "market_id": forecast["market_id"],
            "model_version": forecast["model_version"],
            "outcomes": forecast["outcomes"],
            "raw_probabilities": forecast["raw_probabilities"],
            "probabilities": forecast["probabilities"],
            "winning_selection": winning_selection,
            "settlement_status": settlement_status,
        })
        audit_records.append({
            "forecast_id": forecast_id,
            "fixture_id": forecast["fixture_id"],
            "market_id": forecast["market_id"],
            "model_version": forecast["model_version"],
            "lifecycle_state": state,
            "settlement_status": settlement_status,
            "settlement_id": selected_settlement["settlement_id"] if selected_settlement else None,
            "result_version_id": result_version["result_version_id"] if result_version else None,
            "result_revision": result_version["revision"] if result_version else None,
            "settlement_source": result_version["settlement_source"] if result_version else None,
            "settlement_evidence_ref": result_version["evidence_ref"] if result_version else None,
            "quote_snapshot_id": quote_snapshot["snapshot_id"] if quote_snapshot else None,
            "quote_source": quote_snapshot["source"] if quote_snapshot else None,
            "bookmaker": quote_snapshot["bookmaker"] if quote_snapshot else None,
            "quote_phase": quote_snapshot["quote_phase"] if quote_snapshot else None,
            "quoted_at_utc": quote_snapshot["quoted_at_utc"] if quote_snapshot else None,
            "retrieved_at_utc": quote_snapshot["retrieved_at_utc"] if quote_snapshot else None,
        })

    report = build_shadow_monitoring_report(records)
    report["audit_records"] = audit_records
    return report

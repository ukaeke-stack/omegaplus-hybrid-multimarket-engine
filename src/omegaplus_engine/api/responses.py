"""Stable, JSON-ready response envelopes for the versioned prediction API.

These are transport contracts only. They do not create HTTP routes or authorize serving.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping

from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.markets.contracts import Prediction


def _iso_utc(value: datetime) -> str:
    """Serialize an aware timestamp as RFC 3339 UTC with a Z suffix."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("API timestamps must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def forecast_response(prediction: Prediction) -> dict[str, Any]:
    """Build the canonical API representation for a validated prediction."""
    market = get_market(prediction.market_id)
    if market.status == "planned":
        raise ValueError("planned markets cannot be represented as forecasts")
    return {
        "forecast_id": None,
        "match_id": prediction.match_id,
        "market_id": prediction.market_id,
        "readiness": "research_only",
        "probability_kind": prediction.probability_kind,
        "probabilities": dict(prediction.probabilities),
        "generated_at_utc": _iso_utc(prediction.generated_at_utc),
        "fit_cutoff_utc": _iso_utc(prediction.fit_cutoff_utc),
        "model": {
            "id": prediction.model_id,
            "version": prediction.model_version,
        },
        "dataset_fingerprint": prediction.dataset_fingerprint,
        "feature_version": prediction.feature_version,
        "evaluation": {
            "status": "not_approved_for_serving",
            "report_id": None,
        },
        "warnings": ["Research-only output; not approved for live recommendations."],
        "abstention": None,
    }


def abstention_response(
    *,
    match_id: str,
    market_id: str,
    code: str,
    message: str,
) -> dict[str, Any]:
    """Represent a skipped forecast explicitly; never substitute a numeric value."""
    get_market(market_id)
    if not match_id.strip() or not code.strip() or not message.strip():
        raise ValueError("match_id, abstention code, and message must be non-empty")
    return {
        "forecast_id": None,
        "match_id": match_id,
        "market_id": market_id,
        "status": "abstained",
        "abstention": {"code": code, "message": message},
    }


def error_response(
    *,
    code: str,
    message: str,
    request_id: str | None = None,
    details: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a stable machine-readable API error envelope."""
    if not code.strip() or not message.strip():
        raise ValueError("error code and message must be non-empty")
    result: dict[str, Any] = {"code": code, "message": message}
    if details is not None:
        result["details"] = dict(details)
    if request_id is not None:
        if not request_id.strip():
            raise ValueError("request_id must be non-empty when supplied")
        result["request_id"] = request_id
    return result

"""Market-isolated proper-scoring evaluation for research-enabled contracts.

Each invocation evaluates exactly one catalogue market. It never pools rows
from different markets or treats overlapping event sets as categorical.
"""
from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from typing import Any

from omegaplus_engine.markets.catalog import get_market


def _probability(value: object, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be a finite probability")
    result = float(value)
    if not math.isfinite(result) or not 0.0 <= result <= 1.0:
        raise ValueError(f"{field} must be a finite probability in [0, 1]")
    return result


def _fingerprint(payload: Mapping[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def evaluate_market_forecasts(
    market_id: str,
    forecast_rows: Sequence[Mapping[str, Any]],
    *,
    minimum_sample_size: int = 1,
) -> dict[str, Any]:
    """Score one research market using its declared outcome/probability contract.

    Row schema: {match_id, outcome, probabilities}. The probabilities mapping
    must contain exactly the catalogue's outcomes. Event-set contracts are
    rejected until a dedicated overlapping-event scoring contract is approved.
    """
    market = get_market(market_id)
    # Reject unsupported scoring semantics before lifecycle status so callers
    # receive the actionable contract limitation for event-set markets.
    if market.probability_kind == "event_set":
        raise ValueError("event_set markets require a dedicated event-wise evaluation contract")
    if market.status != "research":
        raise ValueError(f"market {market_id} is not enabled for research evaluation")
    if not isinstance(forecast_rows, Sequence) or isinstance(forecast_rows, (str, bytes)):
        raise ValueError("forecast_rows must be a sequence")
    if isinstance(minimum_sample_size, bool) or not isinstance(minimum_sample_size, int) or minimum_sample_size < 1:
        raise ValueError("minimum_sample_size must be a positive integer")
    if len(forecast_rows) < minimum_sample_size:
        raise ValueError("forecast set is below minimum_sample_size")

    seen: set[str] = set()
    scored = []
    brier_values = []
    log_losses = []
    epsilon = 1e-15
    outcomes = tuple(market.outcomes)
    for index, row in enumerate(forecast_rows):
        if not isinstance(row, Mapping):
            raise ValueError(f"forecast_rows[{index}] must be an object")
        match_id = row.get("match_id")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in seen:
            raise ValueError(f"forecast_rows[{index}] has a missing or duplicate match_id")
        seen.add(match_id)
        outcome = row.get("outcome")
        if outcome not in outcomes:
            raise ValueError(f"forecast_rows[{index}] outcome is outside market {market_id}")
        probabilities = row.get("probabilities")
        if not isinstance(probabilities, Mapping) or set(probabilities) != set(outcomes):
            raise ValueError(f"forecast_rows[{index}] probabilities must exactly match market outcomes")
        p = {name: _probability(probabilities[name], f"{match_id}.{name}") for name in outcomes}
        total = sum(p.values())
        if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=1e-8):
            raise ValueError(f"{match_id} probabilities must sum to one for {market.probability_kind}")
        if market.probability_kind == "binary":
            positive = outcomes[0]
            target = int(outcome == positive)
            brier = (p[positive] - target) ** 2
            loss = -math.log(max(epsilon, p[outcome]))
        else:
            brier = sum((p[name] - int(name == outcome)) ** 2 for name in outcomes)
            loss = -math.log(max(epsilon, p[outcome]))
        brier_values.append(brier)
        log_losses.append(loss)
        scored.append({
            "match_id": match_id,
            "outcome": outcome,
            "probabilities": p,
            "brier_score": brier,
            "log_loss": loss,
        })

    payload = {
        "evaluation_schema": "omegaplus-market-evaluation-v1",
        "market_id": market_id,
        "probability_kind": market.probability_kind,
        "outcomes": list(outcomes),
        "sample_size": len(scored),
        "brier_score": sum(brier_values) / len(brier_values),
        "log_loss": sum(log_losses) / len(log_losses),
        "scored_rows": scored,
        "markets_pooled": False,
        "promotion_eligible": False,
    }
    return {
        **payload,
        "evidence_fingerprint": _fingerprint(payload),
        "status": "research_evaluation_only",
        "limitations": [
            "Only catalogue markets explicitly enabled for research can be evaluated.",
            "Overlapping event-set markets require a dedicated event-wise scoring contract.",
            "This evaluator does not fit models, assess calibration, compare chronological folds, or authorize promotion.",
        ],
    }

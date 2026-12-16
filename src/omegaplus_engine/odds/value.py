"""Fail-closed, point-in-time binary-market value diagnostics.

This module computes price/probability comparisons only. It does not recommend
bets, size stakes, claim profitability, or authorize execution.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timedelta, timezone
from typing import Mapping

from omegaplus_engine.markets.contracts import Prediction
from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.odds.ledger import OddsQuoteLedger


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def analyze_binary_market_value(
    ledger: OddsQuoteLedger,
    quote_ids: tuple[str, ...] | list[str],
    prediction: Prediction,
    approval_id: str,
    probability_intervals: Mapping[str, tuple[float, float]],
    *,
    as_of_utc: datetime,
    max_quote_age: timedelta,
    max_snapshot_skew: timedelta = timedelta(seconds=30),
    max_prediction_age: timedelta = timedelta(hours=24),
) -> dict:
    """Calculate de-vigged market probabilities and EV bounds for one book.

    Requires a complete binary outcome set from one source/bookmaker snapshot,
    authoritative quote-source approvals in the ledger, a separately reviewed
    model approval record, and explicit model probability intervals.
    """
    as_of = _utc(as_of_utc, "as_of_utc")
    for name, value in (("max_quote_age", max_quote_age),
                        ("max_snapshot_skew", max_snapshot_skew),
                        ("max_prediction_age", max_prediction_age)):
        if not isinstance(value, timedelta) or value.total_seconds() < 0:
            raise ValueError(f"{name} must be a non-negative timedelta")
    if max_quote_age.total_seconds() == 0 or max_prediction_age.total_seconds() == 0:
        raise ValueError("max_quote_age and max_prediction_age must be positive")
    if not isinstance(ledger, OddsQuoteLedger):
        raise ValueError("ledger must be an OddsQuoteLedger")
    if not isinstance(prediction, Prediction) or not isinstance(approval_id, str) or not approval_id.strip():
        raise ValueError("a validated Prediction and persisted approval_id are required")
    approval = ledger.get_model_value_approval(approval_id)

    market = get_market(prediction.market_id)
    if market.probability_kind != "binary" or market.status != "research":
        raise ValueError("value analysis currently supports research-status binary markets only")
    if prediction.probability_kind != "binary":
        raise ValueError("prediction must contain binary probabilities")
    if (approval["model_id"], approval["model_version"], approval["market_id"],
        approval["dataset_fingerprint"], approval["feature_version"]) != (
        prediction.model_id, prediction.model_version, prediction.market_id,
        prediction.dataset_fingerprint, prediction.feature_version
    ):
        raise ValueError("model approval does not match prediction identity and provenance")
    generated = prediction.generated_at_utc
    if datetime.fromisoformat(approval["approved_at_utc"].replace("Z", "+00:00")) > generated or datetime.fromisoformat(approval["effective_from_utc"].replace("Z", "+00:00")) > generated:
        raise ValueError("model approval was not effective when prediction was generated")
    if approval["expires_at_utc"] is not None:
        expires = datetime.fromisoformat(approval["expires_at_utc"].replace("Z", "+00:00"))
        if generated >= expires or as_of >= expires:
            raise ValueError("model approval is expired for prediction or analysis time")
    if generated > as_of or as_of - generated > max_prediction_age:
        raise ValueError("prediction is future-dated or stale")
    if prediction.fit_cutoff_utc >= generated:
        raise ValueError("prediction fit cutoff must precede generation")
    if not isinstance(probability_intervals, Mapping):
        raise ValueError("probability_intervals must be a mapping")
    if not isinstance(quote_ids, (tuple, list)):
        raise ValueError("quote_ids must be a tuple or list")
    if set(probability_intervals) != set(market.outcomes):
        raise ValueError("probability_intervals must cover every market outcome exactly")

    intervals: dict[str, tuple[float, float]] = {}
    for outcome in market.outcomes:
        pair = probability_intervals[outcome]
        if not isinstance(pair, (tuple, list)) or len(pair) != 2:
            raise ValueError(f"interval for {outcome} must be a (lower, upper) pair")
        lower, upper = pair
        point = prediction.probabilities[outcome]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in (lower, upper)):
            raise ValueError(f"interval for {outcome} must be finite")
        if not 0 <= lower <= point <= upper <= 1:
            raise ValueError(f"interval for {outcome} must contain its model probability within [0, 1]")
        intervals[outcome] = (float(lower), float(upper))
    first_outcome, second_outcome = market.outcomes
    first_interval, second_interval = intervals[first_outcome], intervals[second_outcome]
    if not (math.isclose(first_interval[0] + second_interval[1], 1.0, abs_tol=1e-8)
            and math.isclose(first_interval[1] + second_interval[0], 1.0, abs_tol=1e-8)):
        raise ValueError("binary probability intervals must be complementary across outcomes")

    lower_total = sum(bounds[0] for bounds in intervals.values())
    upper_total = sum(bounds[1] for bounds in intervals.values())
    if lower_total > 1.0 + 1e-9 or upper_total < 1.0 - 1e-9:
        raise ValueError("probability intervals are jointly infeasible for a normalized outcome distribution")

    ids = tuple(quote_ids)
    if any(not isinstance(item, str) or not item.strip() for item in ids):
        raise ValueError("quote_ids must contain non-empty strings")
    if len(ids) != len(market.outcomes) or len(set(ids)) != len(ids):
        raise ValueError("provide exactly one unique quote ID for each market outcome")
    eligible = {
        row["quote_id"]: row
        for row in ledger.list_quotes(eligible_only=True, as_of_utc=as_of)
    }
    if any(quote_id not in eligible for quote_id in ids):
        raise ValueError("one or more quotes lack authoritative source approval or are not eligible")
    quotes = [eligible[quote_id] for quote_id in ids]
    first = quotes[0]
    if prediction.match_id != first["match_id"] or prediction.market_id != first["market_id"]:
        raise ValueError("prediction fixture/market identity does not match selected quotes")
    identity_fields = ("match_id", "market_id", "bookmaker_id", "source_id",
                       "source_terms_reference", "kickoff_utc", "line")
    if any(any(q[field] != first[field] for field in identity_fields) for q in quotes[1:]):
        raise ValueError("quotes must belong to one fixture, market, bookmaker, source, terms, line and kickoff")
    if {q["selection"] for q in quotes} != set(market.outcomes):
        raise ValueError("quote set must contain every market outcome exactly once")
    retrieved = [datetime.fromisoformat(q["retrieved_at_utc"].replace("Z", "+00:00")) for q in quotes]
    if any(as_of - stamp > max_quote_age for stamp in retrieved):
        raise ValueError("one or more quote observations are stale")
    if max(retrieved) - min(retrieved) > max_snapshot_skew:
        raise ValueError("quote observations are not a sufficiently coherent snapshot")
    kickoff = datetime.fromisoformat(first["kickoff_utc"].replace("Z", "+00:00"))
    if generated >= kickoff or as_of >= kickoff:
        raise ValueError("value analysis requires a pre-match prediction and quote snapshot")

    odds = {q["selection"]: float(q["decimal_odds"]) for q in quotes}
    implied = {outcome: 1.0 / odds[outcome] for outcome in market.outcomes}
    overround = sum(implied.values())
    if not math.isfinite(overround) or overround <= 0:
        raise ValueError("invalid implied-probability overround")
    fair = {outcome: implied[outcome] / overround for outcome in market.outcomes}
    results = {}
    for outcome in market.outcomes:
        point = float(prediction.probabilities[outcome])
        lower, upper = intervals[outcome]
        price = odds[outcome]
        expected_return = point * price - 1.0
        expected_lower = lower * price - 1.0
        expected_upper = upper * price - 1.0
        if expected_lower > 0:
            diagnostic = "positive_across_supplied_interval"
        elif expected_return > 0:
            diagnostic = "positive_at_point_estimate_only"
        else:
            diagnostic = "non_positive_at_point_estimate"
        results[outcome] = {
            "decimal_odds": price,
            "break_even_probability": 1.0 / price,
            "raw_implied_probability": implied[outcome],
            "de_vigged_market_probability": fair[outcome],
            "model_probability": point,
            "model_probability_interval": [lower, upper],
            "probability_edge": point - fair[outcome],
            "expected_return_per_unit": expected_return,
            "expected_return_interval": [expected_lower, expected_upper],
            "diagnostic_classification": diagnostic,
        }
    payload = {
        "match_id": first["match_id"], "market_id": first["market_id"],
        "bookmaker_id": first["bookmaker_id"], "source_id": first["source_id"],
        "quote_ids": sorted(ids), "prediction_model_id": prediction.model_id,
        "prediction_model_version": prediction.model_version,
        "approval_id": approval["approval_id"], "approval_evidence_reference": approval["evidence_reference"],
        "as_of_utc": as_of.isoformat(), "overround": overround,
        "margin_estimate": overround - 1.0,
        "de_vig_method": "proportional_normalization",
        "outcomes": results,
        "uncertainty_method": "caller-supplied probability intervals; not inferred by this function",
        "execution_authorized": False, "bet_recommendation": False,
    }
    payload["analysis_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return payload

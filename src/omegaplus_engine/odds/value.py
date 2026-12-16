"""Fail-closed, point-in-time binary-market value diagnostics.

This module computes price/probability comparisons only. It does not recommend
bets, size stakes, claim profitability, or authorize execution.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Mapping

from omegaplus_engine.markets.contracts import Prediction
from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.odds.ledger import OddsQuoteLedger


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class ModelValueApproval:
    """Explicit independent-review record bound to one model/market contract.

    The approver and evidence reference must be authenticated by the caller's
    governance process; this record alone is not a cryptographic attestation.
    """

    approval_id: str
    model_id: str
    model_version: str
    market_id: str
    dataset_fingerprint: str
    feature_version: str
    evidence_reference: str
    approver_id: str
    approved_at_utc: datetime
    effective_from_utc: datetime
    expires_at_utc: datetime | None = None

    def __post_init__(self) -> None:
        for name in ("approval_id", "model_id", "model_version", "market_id",
                     "dataset_fingerprint", "feature_version", "evidence_reference", "approver_id"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        approved = _utc(self.approved_at_utc, "approved_at_utc")
        effective = _utc(self.effective_from_utc, "effective_from_utc")
        expires = _utc(self.expires_at_utc, "expires_at_utc") if self.expires_at_utc else None
        if effective < approved:
            raise ValueError("effective_from_utc cannot precede approval")
        if expires is not None and expires <= effective:
            raise ValueError("expires_at_utc must follow effective_from_utc")
        object.__setattr__(self, "approved_at_utc", approved)
        object.__setattr__(self, "effective_from_utc", effective)
        object.__setattr__(self, "expires_at_utc", expires)


def analyze_binary_market_value(
    ledger: OddsQuoteLedger,
    quote_ids: tuple[str, ...] | list[str],
    prediction: Prediction,
    approval: ModelValueApproval,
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
    if not isinstance(prediction, Prediction) or not isinstance(approval, ModelValueApproval):
        raise ValueError("a validated Prediction and ModelValueApproval are required")

    market = get_market(prediction.market_id)
    if market.probability_kind != "binary" or market.status != "research":
        raise ValueError("value analysis currently supports research-status binary markets only")
    if prediction.probability_kind != "binary":
        raise ValueError("prediction must contain binary probabilities")
    if (approval.model_id, approval.model_version, approval.market_id,
        approval.dataset_fingerprint, approval.feature_version) != (
        prediction.model_id, prediction.model_version, prediction.market_id,
        prediction.dataset_fingerprint, prediction.feature_version
    ):
        raise ValueError("model approval does not match prediction identity and provenance")
    generated = prediction.generated_at_utc
    if approval.approved_at_utc > generated or approval.effective_from_utc > generated:
        raise ValueError("model approval was not effective when prediction was generated")
    if approval.expires_at_utc is not None and generated >= approval.expires_at_utc:
        raise ValueError("model approval had expired when prediction was generated")
    if generated > as_of or as_of - generated > max_prediction_age:
        raise ValueError("prediction is future-dated or stale")
    if prediction.fit_cutoff_utc >= generated:
        raise ValueError("prediction fit cutoff must precede generation")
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

    ids = tuple(quote_ids)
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
        results[outcome] = {
            "decimal_odds": price,
            "raw_implied_probability": implied[outcome],
            "de_vigged_market_probability": fair[outcome],
            "model_probability": point,
            "model_probability_interval": [lower, upper],
            "probability_edge": point - fair[outcome],
            "expected_return_per_unit": point * price - 1.0,
            "expected_return_interval": [lower * price - 1.0, upper * price - 1.0],
        }
    payload = {
        "match_id": first["match_id"], "market_id": first["market_id"],
        "bookmaker_id": first["bookmaker_id"], "source_id": first["source_id"],
        "quote_ids": sorted(ids), "prediction_model_id": prediction.model_id,
        "prediction_model_version": prediction.model_version,
        "approval_id": approval.approval_id, "approval_evidence_reference": approval.evidence_reference,
        "as_of_utc": as_of.isoformat(), "overround": overround,
        "margin_estimate": overround - 1.0, "outcomes": results,
        "uncertainty_method": "caller-supplied probability intervals; not inferred by this function",
        "execution_authorized": False, "bet_recommendation": False,
    }
    payload["analysis_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return payload

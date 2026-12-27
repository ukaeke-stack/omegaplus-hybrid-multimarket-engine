"""Fixture-level, offer-specific opportunity evaluation.

This module consumes already-authorized, point-in-time fixture, bookmaker-offer
and model-forecast snapshots. It does not fetch providers or promote research
models. Probability, expected value, uncertainty and evidence quality remain
separate fields so downstream ranking cannot hide weak evidence.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from math import isfinite
from decimal import Decimal, InvalidOperation
from typing import Iterable


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _probability(value: float, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise ValueError(f"{field} must be in [0, 1]")
    return float(value)


def _decimal(value: Decimal | str | int, field: str) -> Decimal:
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError(f"{field} must be Decimal, string or integer; float is not accepted")
    try:
        result = value if isinstance(value, Decimal) else Decimal(value)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError(f"{field} must be a finite decimal") from exc
    if not result.is_finite():
        raise ValueError(f"{field} must be finite")
    return result


@dataclass(frozen=True, slots=True)
class FixtureSnapshot:
    fixture_id: str
    competition: str
    home_team: str
    away_team: str
    kickoff_utc: datetime
    observed_at_utc: datetime
    source_id: str
    identity_verified: bool

    def __post_init__(self) -> None:
        for field in ("fixture_id", "competition", "home_team", "away_team", "source_id"):
            if not isinstance(getattr(self, field), str) or not getattr(self, field).strip():
                raise ValueError(f"{field} must be non-empty")
        kickoff = _utc(self.kickoff_utc, "kickoff_utc")
        observed = _utc(self.observed_at_utc, "observed_at_utc")
        if not isinstance(self.identity_verified, bool):
            raise ValueError("identity_verified must be a boolean")
        if observed > kickoff:
            raise ValueError("fixture observation cannot occur after kickoff")
        object.__setattr__(self, "kickoff_utc", kickoff)
        object.__setattr__(self, "observed_at_utc", observed)


@dataclass(frozen=True, slots=True)
class MarketOfferSnapshot:
    offer_id: str
    fixture_id: str
    provider_id: str
    bookmaker: str
    market_family: str
    market_id: str
    selection: str
    line: Decimal | str | int | None
    period: str
    decimal_odds: Decimal | str | int
    quoted_at_utc: datetime
    retrieved_at_utc: datetime
    settlement_rules_id: str
    settlement_model: str
    source_authorized: bool
    available: bool = True

    def __post_init__(self) -> None:
        for field in ("offer_id", "fixture_id", "provider_id", "bookmaker", "market_family",
                      "market_id", "selection", "period", "settlement_rules_id", "settlement_model"):
            if not isinstance(getattr(self, field), str) or not getattr(self, field).strip():
                raise ValueError(f"{field} must be non-empty")
        odds = _decimal(self.decimal_odds, "decimal_odds")
        if odds <= 1:
            raise ValueError("decimal_odds must be greater than 1")
        if self.line is not None:
            line = _decimal(self.line, "line")
            object.__setattr__(self, "line", line.normalize())
        object.__setattr__(self, "decimal_odds", odds)
        quoted = _utc(self.quoted_at_utc, "quoted_at_utc")
        retrieved = _utc(self.retrieved_at_utc, "retrieved_at_utc")
        if not isinstance(self.source_authorized, bool) or not isinstance(self.available, bool):
            raise ValueError("source_authorized and available must be booleans")
        if quoted > retrieved:
            raise ValueError("quote timestamp cannot be after retrieval timestamp")
        object.__setattr__(self, "quoted_at_utc", quoted)
        object.__setattr__(self, "retrieved_at_utc", retrieved)


@dataclass(frozen=True, slots=True)
class SelectionForecast:
    fixture_id: str
    market_id: str
    selection: str
    line: Decimal | str | int | None
    probability: float
    lower_probability: float
    upper_probability: float
    model_id: str
    model_version: str
    generated_at_utc: datetime
    feature_cutoff_utc: datetime
    model_status: str
    calibration_status: str
    evidence_reference: str

    def __post_init__(self) -> None:
        for field in ("fixture_id", "market_id", "selection", "model_id", "model_version",
                      "model_status", "calibration_status", "evidence_reference"):
            if not isinstance(getattr(self, field), str) or not getattr(self, field).strip():
                raise ValueError(f"{field} must be non-empty")
        probability = _probability(self.probability, "probability")
        lower = _probability(self.lower_probability, "lower_probability")
        upper = _probability(self.upper_probability, "upper_probability")
        if not lower <= probability <= upper:
            raise ValueError("probability interval must contain the point estimate")
        if self.model_status not in {"research", "validated"}:
            raise ValueError("model_status must be research or validated")
        if self.calibration_status not in {"uncalibrated", "calibrated"}:
            raise ValueError("unsupported calibration_status")
        if self.line is not None:
            line = _decimal(self.line, "forecast line")
            object.__setattr__(self, "line", line.normalize())
        generated = _utc(self.generated_at_utc, "generated_at_utc")
        cutoff = _utc(self.feature_cutoff_utc, "feature_cutoff_utc")
        if cutoff > generated:
            raise ValueError("feature cutoff cannot be after forecast generation")
        object.__setattr__(self, "probability", probability)
        object.__setattr__(self, "lower_probability", lower)
        object.__setattr__(self, "upper_probability", upper)
        object.__setattr__(self, "generated_at_utc", generated)
        object.__setattr__(self, "feature_cutoff_utc", cutoff)


@dataclass(frozen=True, slots=True)
class OpportunityPolicy:
    maximum_quote_age_seconds: int = 300
    minimum_probability: float = 0.0
    minimum_expected_value: float = 0.0
    minimum_conservative_expected_value: float = 0.0
    require_validated_model: bool = True
    require_calibrated_probability: bool = True

    def __post_init__(self) -> None:
        if (isinstance(self.maximum_quote_age_seconds, bool)
                or not isinstance(self.maximum_quote_age_seconds, int)
                or self.maximum_quote_age_seconds < 0):
            raise ValueError("maximum_quote_age_seconds must be a non-negative integer")
        for field in ("minimum_probability",):
            _probability(getattr(self, field), field)
        for field in ("minimum_expected_value", "minimum_conservative_expected_value"):
            value = getattr(self, field)
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not isfinite(value)):
                raise ValueError(f"{field} must be finite numeric")


@dataclass(frozen=True, slots=True)
class OpportunityEvaluation:
    fixture_id: str
    market_id: str
    selection: str
    line: Decimal | None
    offer_id: str
    bookmaker: str
    decimal_odds: Decimal
    probability: float
    lower_probability: float
    upper_probability: float
    implied_probability: float
    expected_value_per_unit: float
    conservative_expected_value_per_unit: float
    probability_rank_score: float
    value_rank_score: float
    evidence_quality: float
    eligible: bool
    rejection_reasons: tuple[str, ...]
    model_id: str
    model_version: str


def evaluate_opportunity(
    fixture: FixtureSnapshot,
    offer: MarketOfferSnapshot,
    forecast: SelectionForecast,
    *,
    as_of_utc: datetime,
    evidence_quality: float,
    policy: OpportunityPolicy = OpportunityPolicy(),
) -> OpportunityEvaluation:
    """Evaluate one exact offered selection against one matching forecast.

    V1 deliberately supports binary win/loss settlement only. Push, half-win,
    half-loss, dead-heat and void semantics must use a future explicit payout
    vector rather than being approximated as ordinary binary outcomes.
    """
    as_of = _utc(as_of_utc, "as_of_utc")
    quality = _probability(evidence_quality, "evidence_quality")
    reasons: list[str] = []
    if offer.fixture_id != fixture.fixture_id or forecast.fixture_id != fixture.fixture_id:
        reasons.append("fixture_identity_mismatch")
    if offer.market_id != forecast.market_id or offer.selection != forecast.selection:
        reasons.append("market_selection_mismatch")
    if offer.line != forecast.line:
        reasons.append("offer_forecast_line_mismatch")
    if offer.settlement_model != "binary_win_loss":
        reasons.append("unsupported_settlement_model")
    if not offer.source_authorized:
        reasons.append("offer_source_not_authorized")
    if not offer.available:
        reasons.append("offer_not_available")
    if not fixture.identity_verified:
        reasons.append("fixture_identity_not_verified")
    if offer.quoted_at_utc > as_of or offer.retrieved_at_utc > as_of:
        reasons.append("offer_observed_after_evaluation_time")
    age = (as_of - offer.quoted_at_utc).total_seconds()
    if age > policy.maximum_quote_age_seconds:
        reasons.append("stale_market_quote")
    if forecast.generated_at_utc > as_of or forecast.generated_at_utc >= fixture.kickoff_utc:
        reasons.append("forecast_not_available_before_evaluation_or_kickoff")
    if forecast.feature_cutoff_utc > forecast.generated_at_utc:
        reasons.append("feature_cutoff_after_forecast")
    if forecast.probability < policy.minimum_probability:
        reasons.append("probability_below_policy_threshold")
    if policy.require_validated_model and forecast.model_status != "validated":
        reasons.append("model_not_validated")
    if policy.require_calibrated_probability and forecast.calibration_status != "calibrated":
        reasons.append("probability_not_calibrated")

    probability = forecast.probability
    odds = float(offer.decimal_odds)
    expected_value = probability * (odds - 1.0) - (1.0 - probability)
    conservative_value = forecast.lower_probability * (odds - 1.0) - (1.0 - forecast.lower_probability)
    if expected_value < policy.minimum_expected_value:
        reasons.append("expected_value_below_policy_threshold")
    if conservative_value < policy.minimum_conservative_expected_value:
        reasons.append("conservative_expected_value_below_policy_threshold")
    return OpportunityEvaluation(
        fixture_id=fixture.fixture_id, market_id=offer.market_id, selection=offer.selection,
        line=offer.line if isinstance(offer.line, Decimal) else None,
        offer_id=offer.offer_id, bookmaker=offer.bookmaker, decimal_odds=offer.decimal_odds,
        probability=probability, lower_probability=forecast.lower_probability,
        upper_probability=forecast.upper_probability,
        implied_probability=1.0 / odds,
        expected_value_per_unit=expected_value,
        conservative_expected_value_per_unit=conservative_value,
        probability_rank_score=probability,
        value_rank_score=expected_value,
        evidence_quality=quality, eligible=not reasons,
        rejection_reasons=tuple(dict.fromkeys(reasons)),
        model_id=forecast.model_id, model_version=forecast.model_version,
    )


def rank_opportunities(
    evaluations: Iterable[OpportunityEvaluation],
) -> dict[str, tuple[OpportunityEvaluation, ...]]:
    """Return distinct rankings; never collapse probability and value into one score."""
    rows = tuple(evaluations)
    eligible = tuple(row for row in rows if row.eligible)
    return {
        "by_probability": tuple(sorted(eligible, key=lambda row: (
            -row.probability_rank_score, -row.evidence_quality, row.fixture_id, row.offer_id
        ))),
        "by_value": tuple(sorted(eligible, key=lambda row: (
            -row.value_rank_score, -row.evidence_quality, row.fixture_id, row.offer_id
        ))),
        "by_evidence_quality": tuple(sorted(eligible, key=lambda row: (
            -row.evidence_quality, -row.probability_rank_score, row.fixture_id, row.offer_id
        ))),
        "rejected": tuple(sorted((row for row in rows if not row.eligible), key=lambda row: (
            row.fixture_id, row.offer_id
        ))),
    }

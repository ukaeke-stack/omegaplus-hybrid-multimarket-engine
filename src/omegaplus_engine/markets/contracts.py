"""Typed requests and validated probability predictions for each market."""
from __future__ import annotations

import math
from dataclasses import dataclass
from types import MappingProxyType
from datetime import datetime, timezone
from typing import Mapping

from omegaplus_engine.markets.catalog import get_market


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _validated_probabilities(market, probabilities: Mapping[str, float]) -> Mapping[str, float]:
    if not isinstance(probabilities, Mapping):
        raise ValueError("probabilities must be a mapping of catalogue outcomes to values")
    values = dict(probabilities)
    if set(values) != set(market.outcomes):
        raise ValueError("probability keys must match the complete market outcome universe exactly")
    for key, value in values.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError("probability outcome identifiers must be non-empty strings")
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0.0 <= value <= 1.0:
            raise ValueError(f"probability for {key} must be finite and in [0, 1]")
    if market.probability_kind in {"binary", "categorical"} and not math.isclose(
        sum(values.values()), 1.0, rel_tol=0.0, abs_tol=1e-8
    ):
        raise ValueError("binary and categorical probabilities must sum to 1")
    # Event-set outcomes may overlap, so their probabilities are not normalized.
    return MappingProxyType(values)


@dataclass(frozen=True, slots=True)
class PredictionRequest:
    match_id: str
    market_id: str
    kickoff_utc: datetime

    def __post_init__(self) -> None:
        if not self.match_id.strip():
            raise ValueError("match_id must be non-empty")
        get_market(self.market_id)
        object.__setattr__(self, "kickoff_utc", _aware_utc(self.kickoff_utc, "kickoff_utc"))


@dataclass(frozen=True, slots=True)
class Prediction:
    match_id: str
    market_id: str
    probabilities: Mapping[str, float]
    generated_at_utc: datetime
    model_id: str
    model_version: str
    fit_cutoff_utc: datetime
    dataset_fingerprint: str
    feature_version: str
    probability_kind: str | None = None

    def __post_init__(self) -> None:
        market = get_market(self.market_id)
        if market.status == "planned":
            raise ValueError(f"Market {self.market_id} is not enabled for predictions")
        if not self.match_id.strip() or not self.model_id.strip() or not self.model_version.strip():
            raise ValueError("match and model identity fields must be non-empty")
        if not self.dataset_fingerprint.strip() or not self.feature_version.strip():
            raise ValueError("dataset_fingerprint and feature_version must be non-empty")
        generated = _aware_utc(self.generated_at_utc, "generated_at_utc")
        cutoff = _aware_utc(self.fit_cutoff_utc, "fit_cutoff_utc")
        if cutoff >= generated:
            raise ValueError("fit_cutoff_utc must be earlier than generated_at_utc")
        kind = self.probability_kind or market.probability_kind
        if kind != market.probability_kind:
            raise ValueError(f"{self.market_id} requires probability_kind={market.probability_kind}")
        values = _validated_probabilities(market, self.probabilities)
        object.__setattr__(self, "probabilities", values)
        object.__setattr__(self, "generated_at_utc", generated)
        object.__setattr__(self, "fit_cutoff_utc", cutoff)
        object.__setattr__(self, "probability_kind", kind)

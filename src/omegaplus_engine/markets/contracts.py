"""Typed request, forecast and model protocol shared by specialist market models."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Mapping, Protocol, runtime_checkable

from omegaplus_engine.markets.registry import MARKET_REGISTRY, MarketStatus, get_market


@dataclass(frozen=True, slots=True)
class PredictionRequest:
    match_id: str
    market_id: str
    kickoff_utc: datetime
    context: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.match_id.strip():
            raise ValueError("match_id must not be empty")
        if self.market_id not in MARKET_REGISTRY:
            raise KeyError(f"Unknown market_id: {self.market_id}")
        _require_aware(self.kickoff_utc, "kickoff_utc")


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
    status: str = "experimental"
    probability_kind: str = "categorical"
    metadata: Mapping[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        definition = get_market(self.market_id)
        if definition.status in (MarketStatus.PLANNED, MarketStatus.DISABLED):
            raise ValueError(f"Market {self.market_id!r} is not enabled for predictions")
        if not self.match_id.strip() or not self.model_id.strip() or not self.model_version.strip():
            raise ValueError("match_id, model_id and model_version must not be empty")
        _require_aware(self.generated_at_utc, "generated_at_utc")
        _require_aware(self.fit_cutoff_utc, "fit_cutoff_utc")
        if self.fit_cutoff_utc >= self.generated_at_utc:
            raise ValueError("fit_cutoff_utc must be earlier than generated_at_utc")
        if not self.dataset_fingerprint.strip() or not self.feature_version.strip():
            raise ValueError("dataset_fingerprint and feature_version must not be empty")
        if not self.probabilities:
            raise ValueError("probabilities must not be empty")
        if self.probability_kind not in {"categorical", "binary", "event_set"}:
            raise ValueError("probability_kind must be categorical, binary or event_set")
        if self.probability_kind == "categorical" and len(self.probabilities) < 2:
            raise ValueError("categorical distributions require at least two outcomes")
        if self.probability_kind == "binary" and len(self.probabilities) != 2:
            raise ValueError("binary distributions require exactly two outcomes")
        total = 0.0
        for label, raw_probability in self.probabilities.items():
            if not label.strip():
                raise ValueError("probability labels must not be empty")
            probability = float(raw_probability)
            if not math.isfinite(probability) or not 0.0 <= probability <= 1.0:
                raise ValueError(f"Probability for {label!r} must be finite and in [0, 1]")
            total += probability
        if self.probability_kind in {"categorical", "binary"} and not math.isclose(
            total, 1.0, rel_tol=0.0, abs_tol=1e-6
        ):
            raise ValueError(f"{self.probability_kind} probability distributions must sum to 1")


@runtime_checkable
class PredictionModel(Protocol):
    """A specialist model owns exactly one market and exposes a common predict method."""

    market_id: str
    model_id: str
    model_version: str

    def predict(self, request: PredictionRequest) -> Prediction:
        ...


def _require_aware(value: datetime, name: str) -> None:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")

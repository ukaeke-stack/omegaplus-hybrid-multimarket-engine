"""Typed, reproducible contracts for evidence-gated strategy experiments.

These records describe research inputs only. They do not approve a strategy for
live predictions or wagering.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from enum import StrEnum
import hashlib
import json
from typing import Any, Mapping


class ExperimentState(StrEnum):
    PROPOSED = "proposed"
    EVALUATED = "evaluated"
    SHADOW = "shadow"
    APPROVED = "approved"
    REJECTED = "rejected"
    RETIRED = "retired"


def _require_text(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")


def _require_utc(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    if value.utcoffset() != timezone.utc.utcoffset(value):
        raise ValueError(f"{field} must be expressed in UTC")


def _canonical_json(value: Mapping[str, Any]) -> str:
    if not isinstance(value, Mapping):
        raise ValueError("parameters must be a mapping")
    try:
        encoded = json.dumps(
            dict(value), sort_keys=True, separators=(",", ":"), allow_nan=False
        )
        decoded = json.loads(encoded)
    except (TypeError, ValueError) as exc:
        raise ValueError("parameters must contain finite JSON-compatible values") from exc
    if not isinstance(decoded, dict):
        raise ValueError("parameters must encode a JSON object")
    return encoded


@dataclass(frozen=True, slots=True)
class StrategySpec:
    strategy_id: str
    market_id: str
    family: str
    parameters_json: str
    hypothesis: str
    code_version: str
    grammar_version: str
    parent_strategy_id: str | None = None

    def __post_init__(self) -> None:
        for field in ("strategy_id", "market_id", "family", "hypothesis",
                      "code_version", "grammar_version"):
            _require_text(getattr(self, field), field)
        if self.parent_strategy_id is not None:
            _require_text(self.parent_strategy_id, "parent_strategy_id")
        try:
            parameters = json.loads(self.parameters_json)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("parameters_json must contain valid JSON") from exc
        if not isinstance(parameters, dict):
            raise ValueError("parameters_json must encode a JSON object")
        canonical = _canonical_json(parameters)
        object.__setattr__(self, "parameters_json", canonical)

    @classmethod
    def from_parameters(
        cls,
        *,
        strategy_id: str,
        market_id: str,
        family: str,
        parameters: Mapping[str, Any],
        hypothesis: str,
        code_version: str,
        grammar_version: str,
        parent_strategy_id: str | None = None,
    ) -> "StrategySpec":
        return cls(
            strategy_id=strategy_id,
            market_id=market_id,
            family=family,
            parameters_json=_canonical_json(parameters),
            hypothesis=hypothesis,
            code_version=code_version,
            grammar_version=grammar_version,
            parent_strategy_id=parent_strategy_id,
        )

    @property
    def parameters(self) -> dict[str, Any]:
        """Return a fresh copy so callers cannot mutate the frozen specification."""
        return json.loads(self.parameters_json)


@dataclass(frozen=True, slots=True)
class TemporalFold:
    fold_id: str
    train_start_utc: datetime
    train_end_utc: datetime
    validation_start_utc: datetime
    validation_end_utc: datetime

    def __post_init__(self) -> None:
        _require_text(self.fold_id, "fold_id")
        for field in ("train_start_utc", "train_end_utc",
                      "validation_start_utc", "validation_end_utc"):
            _require_utc(getattr(self, field), field)
        if not self.train_start_utc < self.train_end_utc:
            raise ValueError("training window must have positive duration")
        if self.train_end_utc > self.validation_start_utc:
            raise ValueError("training data must end no later than validation begins")
        if not self.validation_start_utc < self.validation_end_utc:
            raise ValueError("validation window must have positive duration")


@dataclass(frozen=True, slots=True)
class ExperimentManifest:
    experiment_id: str
    strategy: StrategySpec
    created_at_utc: datetime
    dataset_fingerprint: str
    feature_version: str
    information_cutoff_utc: datetime
    folds: tuple[TemporalFold, ...]
    holdout_id: str
    baseline_ids: tuple[str, ...]
    metric_names: tuple[str, ...]
    promotion_policy_version: str

    def __post_init__(self) -> None:
        for field in ("experiment_id", "dataset_fingerprint", "feature_version",
                      "holdout_id", "promotion_policy_version"):
            _require_text(getattr(self, field), field)
        _require_utc(self.created_at_utc, "created_at_utc")
        _require_utc(self.information_cutoff_utc, "information_cutoff_utc")
        if not isinstance(self.strategy, StrategySpec):
            raise ValueError("strategy must be a StrategySpec")
        if not self.folds:
            raise ValueError("at least one chronological fold is required")
        if len({fold.fold_id for fold in self.folds}) != len(self.folds):
            raise ValueError("fold_id values must be unique")
        ordered = sorted(self.folds, key=lambda fold: fold.validation_start_utc)
        if tuple(ordered) != self.folds:
            raise ValueError("folds must be ordered by validation start")
        for previous, current in zip(ordered, ordered[1:]):
            if current.validation_start_utc < previous.validation_end_utc:
                raise ValueError("validation folds must not overlap")
        if not self.baseline_ids or any(not item.strip() for item in self.baseline_ids):
            raise ValueError("at least one non-empty baseline ID is required")
        if len(set(self.baseline_ids)) != len(self.baseline_ids):
            raise ValueError("baseline IDs must be unique")
        if not self.metric_names or any(not item.strip() for item in self.metric_names):
            raise ValueError("at least one metric name is required")
        if len(set(self.metric_names)) != len(self.metric_names):
            raise ValueError("metric names must be unique")

    @classmethod
    def create(
        cls,
        *,
        strategy: StrategySpec,
        created_at_utc: datetime,
        dataset_fingerprint: str,
        feature_version: str,
        information_cutoff_utc: datetime,
        folds: tuple[TemporalFold, ...],
        holdout_id: str,
        baseline_ids: tuple[str, ...],
        metric_names: tuple[str, ...],
        promotion_policy_version: str,
    ) -> "ExperimentManifest":
        """Build a deterministic ID from the frozen experiment definition."""
        identity = {
            "strategy": {
                "strategy_id": strategy.strategy_id,
                "market_id": strategy.market_id,
                "family": strategy.family,
                "parameters_json": strategy.parameters_json,
                "hypothesis": strategy.hypothesis,
                "code_version": strategy.code_version,
                "grammar_version": strategy.grammar_version,
                "parent_strategy_id": strategy.parent_strategy_id,
            },
            "dataset_fingerprint": dataset_fingerprint,
            "feature_version": feature_version,
            "information_cutoff_utc": information_cutoff_utc.isoformat(),
            "folds": [
                {
                    "fold_id": fold.fold_id,
                    "train_start_utc": fold.train_start_utc.isoformat(),
                    "train_end_utc": fold.train_end_utc.isoformat(),
                    "validation_start_utc": fold.validation_start_utc.isoformat(),
                    "validation_end_utc": fold.validation_end_utc.isoformat(),
                }
                for fold in folds
            ],
            "holdout_id": holdout_id,
            "baseline_ids": list(baseline_ids),
            "metric_names": list(metric_names),
            "promotion_policy_version": promotion_policy_version,
        }
        digest = hashlib.sha256(
            json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        return cls(
            experiment_id=f"exp_{digest}",
            strategy=strategy,
            created_at_utc=created_at_utc,
            dataset_fingerprint=dataset_fingerprint,
            feature_version=feature_version,
            information_cutoff_utc=information_cutoff_utc,
            folds=folds,
            holdout_id=holdout_id,
            baseline_ids=baseline_ids,
            metric_names=metric_names,
            promotion_policy_version=promotion_policy_version,
        )

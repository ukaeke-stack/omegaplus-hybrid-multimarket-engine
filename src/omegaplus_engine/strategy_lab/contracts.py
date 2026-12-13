"""Typed, deterministic contracts for the evidence-gated Strategy Lab.

These records describe experiments; they do not train models, approve releases,
or mutate the production champion.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from enum import StrEnum
import hashlib
import json
import math
from typing import Any, Mapping


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _json_value(value: Any, field: str) -> Any:
    try:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return json.loads(encoded)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must contain finite JSON-compatible values") from exc


class ExperimentState(StrEnum):
    PROPOSED = "proposed"
    EVALUATED = "evaluated"
    SHADOW = "shadow"
    APPROVED = "approved"
    REJECTED = "rejected"
    RETIRED = "retired"


@dataclass(frozen=True, slots=True)
class StrategyCandidate:
    strategy_id: str
    market_id: str
    hypothesis: str
    code_version: str
    grammar_version: str
    parameters: Mapping[str, Any]
    parent_strategy_id: str | None = None

    def __post_init__(self) -> None:
        for field in ("strategy_id", "market_id", "hypothesis", "code_version", "grammar_version"):
            if not getattr(self, field).strip():
                raise ValueError(f"{field} must be non-empty")
        if self.parent_strategy_id is not None and not self.parent_strategy_id.strip():
            raise ValueError("parent_strategy_id must be non-empty when supplied")
        object.__setattr__(self, "parameters", _json_value(self.parameters, "parameters"))


@dataclass(frozen=True, slots=True)
class TemporalFold:
    fold_id: str
    train_cutoff_utc: datetime
    evaluation_start_utc: datetime
    evaluation_end_utc: datetime

    def __post_init__(self) -> None:
        if not self.fold_id.strip():
            raise ValueError("fold_id must be non-empty")
        cutoff = _aware_utc(self.train_cutoff_utc, "train_cutoff_utc")
        start = _aware_utc(self.evaluation_start_utc, "evaluation_start_utc")
        end = _aware_utc(self.evaluation_end_utc, "evaluation_end_utc")
        if cutoff >= start or start >= end:
            raise ValueError("fold requires train cutoff < evaluation start < evaluation end")
        object.__setattr__(self, "train_cutoff_utc", cutoff)
        object.__setattr__(self, "evaluation_start_utc", start)
        object.__setattr__(self, "evaluation_end_utc", end)


@dataclass(frozen=True, slots=True)
class ExperimentManifest:
    experiment_id: str
    created_at_utc: datetime
    candidate: StrategyCandidate
    data_fingerprint: str
    feature_version: str
    max_information_cutoff_utc: datetime
    folds: tuple[TemporalFold, ...]
    holdout_id: str
    baseline_ids: tuple[str, ...]
    champion_strategy_id: str
    metric_names: tuple[str, ...]
    promotion_policy_version: str

    def __post_init__(self) -> None:
        for field in ("experiment_id", "data_fingerprint", "feature_version", "holdout_id",
                      "champion_strategy_id", "promotion_policy_version"):
            if not getattr(self, field).strip():
                raise ValueError(f"{field} must be non-empty")
        created = _aware_utc(self.created_at_utc, "created_at_utc")
        cutoff = _aware_utc(self.max_information_cutoff_utc, "max_information_cutoff_utc")
        if not self.folds:
            raise ValueError("at least one pre-registered temporal fold is required")
        ids = [fold.fold_id for fold in self.folds]
        if len(ids) != len(set(ids)):
            raise ValueError("fold_id values must be unique")
        if len(self.baseline_ids) != len(set(self.baseline_ids)) or not self.baseline_ids:
            raise ValueError("baseline_ids must be non-empty and unique")
        if not self.metric_names or len(self.metric_names) != len(set(self.metric_names)):
            raise ValueError("metric_names must be non-empty and unique")
        if any(fold.train_cutoff_utc > cutoff for fold in self.folds):
            raise ValueError("fold training cutoff cannot exceed manifest information cutoff")
        object.__setattr__(self, "created_at_utc", created)
        object.__setattr__(self, "max_information_cutoff_utc", cutoff)
        object.__setattr__(self, "folds", tuple(self.folds))
        object.__setattr__(self, "baseline_ids", tuple(self.baseline_ids))
        object.__setattr__(self, "metric_names", tuple(self.metric_names))

    @classmethod
    def deterministic_id(cls, payload: Mapping[str, Any]) -> str:
        """Return a stable content ID for a pre-registration payload."""
        normalized = _json_value(payload, "payload")
        canonical = json.dumps(normalized, sort_keys=True, separators=(",", ":"), allow_nan=False)
        return "exp_" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]

    def fingerprint(self) -> str:
        """Hash the immutable manifest content, excluding no evidence fields."""
        payload = asdict(self)
        canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"),
                               default=lambda value: value.isoformat() if isinstance(value, datetime) else value,
                               allow_nan=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class FoldResult:
    experiment_id: str
    fold_id: str
    sample_size: int
    metrics: Mapping[str, float]
    segment_sample_sizes: Mapping[str, int]

    def __post_init__(self) -> None:
        if not self.experiment_id.strip() or not self.fold_id.strip():
            raise ValueError("experiment_id and fold_id must be non-empty")
        if isinstance(self.sample_size, bool) or self.sample_size < 0:
            raise ValueError("sample_size must be a non-negative integer")
        if not self.metrics:
            raise ValueError("metrics must not be empty")
        clean_metrics: dict[str, float] = {}
        for name, value in self.metrics.items():
            number = float(value)
            if not name.strip() or not math.isfinite(number):
                raise ValueError("metric names must be non-empty and metric values finite")
            clean_metrics[name] = number
        clean_segments: dict[str, int] = {}
        for name, count in self.segment_sample_sizes.items():
            if not name.strip() or isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError("segment sample sizes must be non-negative integers")
            clean_segments[name] = count
        object.__setattr__(self, "metrics", clean_metrics)
        object.__setattr__(self, "segment_sample_sizes", clean_segments)


@dataclass(frozen=True, slots=True)
class PromotionDecision:
    experiment_id: str
    state: ExperimentState
    policy_version: str
    gates: Mapping[str, bool]
    reason: str

    def __post_init__(self) -> None:
        if not self.experiment_id.strip() or not self.policy_version.strip() or not self.reason.strip():
            raise ValueError("decision identity, policy version, and reason must be non-empty")
        if not self.gates:
            raise ValueError("at least one explicit promotion gate is required")
        if any(not name.strip() or not isinstance(passed, bool) for name, passed in self.gates.items()):
            raise ValueError("promotion gates must map non-empty names to booleans")
        if self.state == ExperimentState.APPROVED and not all(self.gates.values()):
            raise ValueError("an experiment cannot be approved while any promotion gate fails")
        if self.state == ExperimentState.SHADOW and not all(self.gates.values()):
            raise ValueError("shadow evaluation requires all offline integrity gates to pass")
        object.__setattr__(self, "gates", dict(self.gates))

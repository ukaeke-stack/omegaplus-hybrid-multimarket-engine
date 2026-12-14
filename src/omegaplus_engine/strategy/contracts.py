"""Immutable, reproducible contracts for strategy candidates and experiments."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import math
import json
from typing import Any, Mapping


def _non_empty(value: str, field_name: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value.strip()


def _utc(value: datetime, field_name: str) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _canonical_json(value: Any, field_name: str) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must contain finite JSON-compatible values") from exc


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical_json(value, "identity payload").encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class StrategyCandidate:
    """A versioned hypothesis; it is not itself an approved production model."""
    market_id: str
    strategy_family: str
    parameters: Mapping[str, Any]
    code_version: str
    hypothesis: str
    parent_strategy_id: str | None = None
    candidate_id: str = field(init=False)
    _parameters_json: str = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        market_id = _non_empty(self.market_id, "market_id")
        family = _non_empty(self.strategy_family, "strategy_family")
        code_version = _non_empty(self.code_version, "code_version")
        hypothesis = _non_empty(self.hypothesis, "hypothesis")
        if not isinstance(self.parameters, Mapping):
            raise ValueError("parameters must be a mapping")
        params_json = _canonical_json(dict(self.parameters), "parameters")
        parent = self.parent_strategy_id
        if parent is not None:
            parent = _non_empty(parent, "parent_strategy_id")
        identity = {"market_id": market_id, "strategy_family": family,
                    "parameters": json.loads(params_json), "code_version": code_version,
                    "hypothesis": hypothesis, "parent_strategy_id": parent}
        for name, value in (("market_id", market_id), ("strategy_family", family),
                            ("code_version", code_version), ("hypothesis", hypothesis),
                            ("parent_strategy_id", parent)):
            object.__setattr__(self, name, value)
        object.__setattr__(self, "_parameters_json", params_json)
        object.__setattr__(self, "candidate_id", f"strategy_{_digest(identity)[:24]}")

    @property
    def parameters_json(self) -> str:
        return self._parameters_json

    @property
    def artifact_fingerprint(self) -> str:
        """SHA-256 of the frozen candidate manifest, including declared code version."""
        return "sha256:" + _digest(self.to_dict())

    def to_dict(self) -> dict[str, Any]:
        return {"candidate_id": self.candidate_id, "market_id": self.market_id,
                "strategy_family": self.strategy_family, "parameters": json.loads(self._parameters_json),
                "code_version": self.code_version, "hypothesis": self.hypothesis,
                "parent_strategy_id": self.parent_strategy_id}


@dataclass(frozen=True, slots=True)
class ExperimentManifest:
    """Pre-registered experiment definition, frozen before candidate evaluation."""
    candidate: StrategyCandidate
    dataset_fingerprint: str
    feature_version: str
    fit_cutoff_utc: datetime
    evaluation_windows: tuple[tuple[datetime, datetime], ...]
    benchmark_ids: tuple[str, ...]
    metric_names: tuple[str, ...]
    holdout_id: str
    policy_version: str
    fold_fit_cutoffs_utc: tuple[datetime, ...] = ()
    research_hypothesis_id: str | None = None
    approval_event_id: str | None = None
    experiment_id: str = field(init=False)
    _manifest_json: str = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not isinstance(self.candidate, StrategyCandidate):
            raise ValueError("candidate must be a StrategyCandidate")
        dataset = _non_empty(self.dataset_fingerprint, "dataset_fingerprint")
        feature = _non_empty(self.feature_version, "feature_version")
        holdout = _non_empty(self.holdout_id, "holdout_id")
        policy = _non_empty(self.policy_version, "policy_version")
        cutoff_datetime = self.fit_cutoff_utc.astimezone(timezone.utc)
        cutoff = _utc(self.fit_cutoff_utc, "fit_cutoff_utc")
        windows = []
        previous_end = None
        for index, pair in enumerate(self.evaluation_windows):
            if len(pair) != 2:
                raise ValueError("each evaluation window must contain start and end")
            start_text = _utc(pair[0], f"evaluation_windows[{index}].start")
            end_text = _utc(pair[1], f"evaluation_windows[{index}].end")
            start, end = pair[0].astimezone(timezone.utc), pair[1].astimezone(timezone.utc)
            if start >= end or (previous_end is not None and start < previous_end):
                raise ValueError("evaluation windows must be ordered, non-empty, and non-overlapping")
            if cutoff_datetime >= start:
                raise ValueError("fit_cutoff_utc must be earlier than every evaluation window")
            previous_end = end
            windows.append({"start_utc": start_text, "end_utc": end_text})
        if not windows:
            raise ValueError("at least one evaluation window is required")
        fold_cutoffs = self.fold_fit_cutoffs_utc or tuple(self.fit_cutoff_utc for _ in windows)
        if len(fold_cutoffs) != len(windows):
            raise ValueError("fold_fit_cutoffs_utc must contain one cutoff per evaluation window")
        normalized_fold_cutoff_values = []
        normalized_fold_cutoff_text = []
        for index, value in enumerate(fold_cutoffs):
            text_value = _utc(value, f"fold_fit_cutoffs_utc[{index}]")
            cutoff_value = value.astimezone(timezone.utc)
            window_start = datetime.fromisoformat(windows[index]["start_utc"].replace("Z", "+00:00"))
            if cutoff_value >= window_start:
                raise ValueError("each fold fit cutoff must be earlier than its evaluation window")
            normalized_fold_cutoff_values.append(cutoff_value)
            normalized_fold_cutoff_text.append(text_value)
        if not self.benchmark_ids or not self.metric_names:
            raise ValueError("benchmark_ids and metric_names must not be empty")
        benchmarks = tuple(_non_empty(x, "benchmark_id") for x in self.benchmark_ids)
        metrics = tuple(_non_empty(x, "metric_name") for x in self.metric_names)
        if len(set(benchmarks)) != len(benchmarks) or len(set(metrics)) != len(metrics):
            raise ValueError("benchmark_ids and metric_names must be unique")
        hypothesis_id = self.research_hypothesis_id
        approval_id = self.approval_event_id
        if (hypothesis_id is None) != (approval_id is None):
            raise ValueError("research_hypothesis_id and approval_event_id must be supplied together")
        if hypothesis_id is not None:
            hypothesis_id = _non_empty(hypothesis_id, "research_hypothesis_id")
            approval_id = _non_empty(approval_id, "approval_event_id")
        payload = {"candidate": self.candidate.to_dict(), "dataset_fingerprint": dataset,
                   "feature_version": feature, "fit_cutoff_utc": cutoff,
                   "evaluation_windows": windows, "fold_fit_cutoffs_utc": normalized_fold_cutoff_text,
                   "benchmark_ids": list(benchmarks),
                   "metric_names": list(metrics), "holdout_id": holdout, "policy_version": policy}
        if hypothesis_id is not None:
            payload["research_hypothesis_id"] = hypothesis_id
            payload["approval_event_id"] = approval_id
        encoded = _canonical_json(payload, "manifest")
        for name, value in (("dataset_fingerprint", dataset), ("feature_version", feature),
                            ("holdout_id", holdout), ("policy_version", policy),
                            ("benchmark_ids", benchmarks), ("metric_names", metrics)):
            object.__setattr__(self, name, value)
        object.__setattr__(self, "fold_fit_cutoffs_utc", tuple(normalized_fold_cutoff_values))
        object.__setattr__(self, "research_hypothesis_id", hypothesis_id)
        object.__setattr__(self, "approval_event_id", approval_id)
        object.__setattr__(self, "_manifest_json", encoded)
        object.__setattr__(self, "experiment_id", f"experiment_{_digest(payload)[:24]}")

    @property
    def manifest_json(self) -> str:
        return self._manifest_json

    def to_dict(self) -> dict[str, Any]:
        return json.loads(self._manifest_json)



@dataclass(frozen=True, slots=True)
class FoldComparison:
    """Candidate-versus-benchmark metrics over one identical temporal fold."""

    fold_index: int
    benchmark_id: str
    sample_size: int
    candidate_log_loss: float
    candidate_brier_score: float
    benchmark_log_loss: float
    benchmark_brier_score: float
    evaluated_at_utc: datetime

    def __post_init__(self) -> None:
        if isinstance(self.fold_index, bool) or not isinstance(self.fold_index, int) or self.fold_index < 0:
            raise ValueError("fold_index must be a non-negative integer")
        _non_empty(self.benchmark_id, "benchmark_id")
        if isinstance(self.sample_size, bool) or not isinstance(self.sample_size, int) or self.sample_size <= 0:
            raise ValueError("sample_size must be a positive integer")
        _utc(self.evaluated_at_utc, "evaluated_at_utc")
        for field_name in (
            "candidate_log_loss", "candidate_brier_score",
            "benchmark_log_loss", "benchmark_brier_score",
        ):
            value = getattr(self, field_name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{field_name} must be finite and non-negative")
            if field_name.endswith("brier_score") and value > 1:
                raise ValueError(f"{field_name} must be between 0 and 1")

    def to_dict(self) -> dict[str, Any]:
        return {
            "fold_index": self.fold_index,
            "benchmark_id": self.benchmark_id,
            "sample_size": self.sample_size,
            "candidate_log_loss": self.candidate_log_loss,
            "candidate_brier_score": self.candidate_brier_score,
            "benchmark_log_loss": self.benchmark_log_loss,
            "benchmark_brier_score": self.benchmark_brier_score,
            "evaluated_at_utc": _utc(self.evaluated_at_utc, "evaluated_at_utc"),
        }

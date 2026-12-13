"""Immutable, deterministic contracts for evidence-gated strategy experiments."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any


class ExperimentState(StrEnum):
    PROPOSED = "proposed"
    EVALUATED = "evaluated"
    SHADOW = "shadow"
    APPROVED = "approved"
    REJECTED = "rejected"
    RETIRED = "retired"


def _required(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")


def _aware(value: datetime, field: str) -> None:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")


def _canonical_json(value: Any, field: str) -> str:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field} must be finite JSON data") from exc


def _digest(payload: Any) -> str:
    encoded = _canonical_json(payload, "identity payload").encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


@dataclass(frozen=True, slots=True)
class StrategyCandidate:
    strategy_id: str
    market_id: str
    grammar_version: str
    code_version: str
    hypothesis: str
    parameters_json: str
    parent_strategy_id: str | None = None

    def __post_init__(self) -> None:
        for field in ("strategy_id", "market_id", "grammar_version", "code_version", "hypothesis"):
            _required(getattr(self, field), field)
        if self.parent_strategy_id is not None:
            _required(self.parent_strategy_id, "parent_strategy_id")
        try:
            parsed = json.loads(self.parameters_json)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("parameters_json must contain a JSON object") from exc
        if not isinstance(parsed, dict):
            raise ValueError("parameters_json must contain a JSON object")
        if _canonical_json(parsed, "parameters_json") != self.parameters_json:
            raise ValueError("parameters_json must use canonical sorted compact JSON")

    @classmethod
    def create(
        cls,
        *,
        market_id: str,
        grammar_version: str,
        code_version: str,
        hypothesis: str,
        parameters: dict[str, Any],
        parent_strategy_id: str | None = None,
    ) -> "StrategyCandidate":
        parameters_json = _canonical_json(parameters, "parameters")
        identity = {
            "market_id": market_id,
            "grammar_version": grammar_version,
            "code_version": code_version,
            "hypothesis": hypothesis,
            "parameters": json.loads(parameters_json),
            "parent_strategy_id": parent_strategy_id,
        }
        return cls(
            strategy_id=_digest(identity),
            market_id=market_id,
            grammar_version=grammar_version,
            code_version=code_version,
            hypothesis=hypothesis,
            parameters_json=parameters_json,
            parent_strategy_id=parent_strategy_id,
        )


@dataclass(frozen=True, slots=True)
class ExperimentManifest:
    experiment_id: str
    candidate: StrategyCandidate
    created_at: datetime
    data_fingerprint: str
    source_provenance: str
    feature_version: str
    information_cutoff: datetime
    fold_plan_json: str
    holdout_id: str
    baseline_ids: tuple[str, ...]
    champion_id: str | None
    policy_version: str

    def __post_init__(self) -> None:
        for field in ("data_fingerprint", "source_provenance", "feature_version", "holdout_id", "policy_version"):
            _required(getattr(self, field), field)
        _aware(self.created_at, "created_at")
        _aware(self.information_cutoff, "information_cutoff")
        if self.information_cutoff > self.created_at:
            raise ValueError("information_cutoff cannot be after experiment creation")
        if not self.experiment_id:
            raise ValueError("experiment_id must be non-empty")
        if not isinstance(self.baseline_ids, tuple) or not self.baseline_ids:
            raise ValueError("baseline_ids must be a non-empty tuple")
        if any(not isinstance(item, str) or not item.strip() for item in self.baseline_ids):
            raise ValueError("baseline_ids must contain non-empty strings")
        if len(set(self.baseline_ids)) != len(self.baseline_ids):
            raise ValueError("baseline_ids must be unique")
        if self.champion_id is not None:
            _required(self.champion_id, "champion_id")
        try:
            folds = json.loads(self.fold_plan_json)
        except (TypeError, json.JSONDecodeError) as exc:
            raise ValueError("fold_plan_json must be canonical JSON") from exc
        if not isinstance(folds, list) or not folds:
            raise ValueError("fold_plan_json must describe a non-empty fold list")
        if _canonical_json(folds, "fold_plan_json") != self.fold_plan_json:
            raise ValueError("fold_plan_json must use canonical sorted compact JSON")

    @classmethod
    def create(
        cls,
        *,
        candidate: StrategyCandidate,
        created_at: datetime,
        data_fingerprint: str,
        source_provenance: str,
        feature_version: str,
        information_cutoff: datetime,
        fold_plan: list[dict[str, Any]],
        holdout_id: str,
        baseline_ids: tuple[str, ...],
        champion_id: str | None,
        policy_version: str,
    ) -> "ExperimentManifest":
        folds_json = _canonical_json(fold_plan, "fold_plan")
        identity = {
            "candidate": candidate.strategy_id,
            "created_at": created_at.isoformat(),
            "data_fingerprint": data_fingerprint,
            "source_provenance": source_provenance,
            "feature_version": feature_version,
            "information_cutoff": information_cutoff.isoformat(),
            "fold_plan": json.loads(folds_json),
            "holdout_id": holdout_id,
            "baseline_ids": baseline_ids,
            "champion_id": champion_id,
            "policy_version": policy_version,
        }
        return cls(
            experiment_id=_digest(identity),
            candidate=candidate,
            created_at=created_at,
            data_fingerprint=data_fingerprint,
            source_provenance=source_provenance,
            feature_version=feature_version,
            information_cutoff=information_cutoff,
            fold_plan_json=folds_json,
            holdout_id=holdout_id,
            baseline_ids=baseline_ids,
            champion_id=champion_id,
            policy_version=policy_version,
        )


@dataclass(frozen=True, slots=True)
class FoldResult:
    experiment_id: str
    fold_id: str
    market_id: str
    sample_size: int
    log_loss: float
    brier_score: float
    baseline_log_loss: float
    baseline_brier_score: float
    evaluated_at: datetime

    def __post_init__(self) -> None:
        for field in ("experiment_id", "fold_id", "market_id"):
            _required(getattr(self, field), field)
        if isinstance(self.sample_size, bool) or not isinstance(self.sample_size, int) or self.sample_size <= 0:
            raise ValueError("sample_size must be a positive integer")
        _aware(self.evaluated_at, "evaluated_at")
        for field in ("log_loss", "brier_score", "baseline_log_loss", "baseline_brier_score"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise ValueError(f"{field} must be finite and non-negative")


@dataclass(frozen=True, slots=True)
class PromotionDecision:
    experiment_id: str
    state: ExperimentState
    policy_version: str
    decided_at: datetime
    reason: str
    approver: str | None = None

    def __post_init__(self) -> None:
        _required(self.experiment_id, "experiment_id")
        _required(self.policy_version, "policy_version")
        _required(self.reason, "reason")
        _aware(self.decided_at, "decided_at")
        if self.state == ExperimentState.APPROVED:
            _required(self.approver or "", "approver")
        if self.state in (ExperimentState.PROPOSED, ExperimentState.EVALUATED) and self.approver:
            raise ValueError("pre-release states cannot carry an approver")

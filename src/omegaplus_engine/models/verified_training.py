"""Training entry points that accept only integrity-verified dataset artifacts.

These functions are research-training interfaces. They do not approve a model
for production, perform evaluation, or deploy anything.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from omegaplus_engine.data.persistent_snapshot import load_verified_snapshot
from omegaplus_engine.data.schema_v2 import to_feature_match_record
from omegaplus_engine.models.expected_goals import (
    ExpectedGoalsModel,
    fit_expected_goals_model,
)
from omegaplus_engine.strategy.runner import (
    DecayedGoalRateModel,
    fit_decayed_goal_rate_model,
)


@dataclass(frozen=True, slots=True)
class TrainingProvenance:
    dataset_sha256: str
    dataset_record_count: int
    dataset_schema_version: str
    dataset_created_at_utc: str
    source_ids: tuple[str, ...]
    source_approval_references: tuple[tuple[str, str], ...]
    reconciliation_reference_source: str
    reconciliation_sources: tuple[str, ...]
    fit_cutoff_utc: str
    model_family: str


@dataclass(frozen=True, slots=True)
class VerifiedTrainingRun:
    model: ExpectedGoalsModel | DecayedGoalRateModel
    provenance: TrainingProvenance


def _load_training_rows(artifact_path: str | Path):
    snapshot, approvals = load_verified_snapshot(artifact_path)
    if set(approvals) != set(snapshot.source_ids):
        raise PermissionError("training blocked: source approval provenance is incomplete")
    if any(not value.strip() for value in approvals.values()):
        raise PermissionError("training blocked: source approval reference is empty")
    rows = tuple(to_feature_match_record(record) for record in snapshot.records)
    if len(rows) != snapshot.record_count:
        raise ValueError("training row count does not match verified dataset manifest")
    return snapshot, approvals, rows


def _provenance(snapshot, approvals, cutoff: datetime, family: str, code_version: str) -> TrainingProvenance:
    if not isinstance(cutoff, datetime) or cutoff.tzinfo is None or cutoff.utcoffset() is None:
        raise ValueError("fit_cutoff_utc must be timezone-aware")
    return TrainingProvenance(
        dataset_sha256=snapshot.content_sha256,
        dataset_record_count=snapshot.record_count,
        dataset_schema_version=snapshot.schema_version,
        dataset_created_at_utc=snapshot.created_at_utc,
        source_ids=snapshot.source_ids,
        source_approval_references=tuple(sorted(approvals.items())),
        reconciliation_reference_source=snapshot.reconciliation_reference_source,
        reconciliation_sources=snapshot.reconciliation_sources,
        fit_cutoff_utc=cutoff.isoformat().replace("+00:00", "Z"),
        model_family=family,
        code_version=code_version,
    )


def train_expected_goals_from_verified_artifact(
    artifact_path: str | Path,
    *,
    fit_cutoff_utc: datetime,
    prior_strength: float = 8.0,
) -> VerifiedTrainingRun:
    """Fit the existing expected-goals estimator from a verified artifact only."""
    snapshot, approvals, rows = _load_training_rows(artifact_path)
    model = fit_expected_goals_model(
        rows, fit_cutoff_utc=fit_cutoff_utc, prior_strength=prior_strength
    )
    if model.training_rows > snapshot.record_count:
        raise ValueError("model training row count exceeds verified snapshot")
    return VerifiedTrainingRun(
        model=model,
        provenance=_provenance(snapshot, approvals, fit_cutoff_utc, "expected_goals"),
    )


def train_decayed_poisson_or_dixon_coles_from_verified_artifact(
    artifact_path: str | Path,
    *,
    fit_cutoff_utc: datetime,
    half_life_days: float,
    prior_strength: float = 8.0,
    rho: float = 0.0,
) -> VerifiedTrainingRun:
    """Fit the existing time-decayed Poisson/Dixon-Coles goal-rate model."""
    snapshot, approvals, rows = _load_training_rows(artifact_path)
    model = fit_decayed_goal_rate_model(
        rows,
        fit_cutoff_utc=fit_cutoff_utc,
        half_life_days=half_life_days,
        prior_strength=prior_strength,
        rho=rho,
    )
    if model.training_rows > snapshot.record_count:
        raise ValueError("model training row count exceeds verified snapshot")
    family = "dixon_coles_decay" if rho else "poisson_decay"
    return VerifiedTrainingRun(
        model=model,
        provenance=_provenance(snapshot, approvals, fit_cutoff_utc, family),
    )

"""Fail-closed execution boundary for pre-registered protected holdout evaluation.

The holdout loader is deliberately a zero-argument callable: it is not invoked
until the complete append-only ledger has been verified and the exact plan has
been found in that ledger. This is an application boundary, not proof that a
caller has never inspected the holdout through another route.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Sequence, TypeVar

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.evaluation.preregistered_plan import PreregisteredEvaluationPlan
from omegaplus_engine.evaluation.preregistration_ledger import PreregistrationLedger
from omegaplus_engine.evaluation.expected_goals_holdout import evaluate_expected_goals_holdout
from omegaplus_engine.models.governed_expected_goals import GovernedExpectedGoalsCandidate

T = TypeVar("T")
R = TypeVar("R")


@dataclass(frozen=True, slots=True)
class ProtectedHoldoutDataset:
    """An independently fingerprinted immutable batch returned by the protected loader."""

    dataset_fingerprint: str
    records: tuple[MatchRecord, ...]

    def __post_init__(self) -> None:
        if not isinstance(self.dataset_fingerprint, str) or len(self.dataset_fingerprint) != 64:
            raise ValueError("protected dataset fingerprint must be a SHA-256 hex digest")
        if any(ch not in "0123456789abcdef" for ch in self.dataset_fingerprint):
            raise ValueError("protected dataset fingerprint must be lowercase SHA-256 hex")
        if not isinstance(self.records, tuple) or not self.records:
            raise ValueError("protected holdout records must be a non-empty tuple")
        if any(not isinstance(row, MatchRecord) for row in self.records):
            raise ValueError("protected holdout records must contain only MatchRecord values")


def run_preregistered_holdout_evaluation(
    ledger: PreregistrationLedger,
    plan: PreregisteredEvaluationPlan,
    load_holdout: Callable[[], T],
    evaluate: Callable[[T, PreregisteredEvaluationPlan], R],
) -> R:
    """Verify exact ledger registration before loading or evaluating holdout data.

    This function fails closed for missing, malformed, mismatched, duplicated,
    or chronologically late registrations. The loader is called only after the
    full ledger chain and exact plan payload have passed verification.
    """
    if not isinstance(ledger, PreregistrationLedger):
        raise TypeError("ledger must be a PreregistrationLedger")
    if not isinstance(plan, PreregisteredEvaluationPlan):
        raise TypeError("plan must be a PreregisteredEvaluationPlan")
    if not callable(load_holdout) or not callable(evaluate):
        raise TypeError("load_holdout and evaluate must be callable")

    # Full-chain and exact-plan checks share one SQLite read snapshot.
    ledger.verify_plan(plan)

    # Critical ordering: no holdout data is requested before all checks above.
    holdout = load_holdout()
    return evaluate(holdout, plan)


def run_preregistered_expected_goals_holdout(
    ledger: PreregistrationLedger,
    plan: PreregisteredEvaluationPlan,
    *,
    candidate_id: str,
    candidate: GovernedExpectedGoalsCandidate,
    load_holdout: Callable[[], ProtectedHoldoutDataset],
) -> dict:
    """Run the governed Over 2.5 scorer only after exact plan and artifact checks.

    The protected loader must return a tuple-backed dataset and its independently
    computed canonical dataset fingerprint. The plan binds that dataset, the
    exact candidate artifact, the evaluation window, and the minimum sample size.
    """
    if not isinstance(candidate, GovernedExpectedGoalsCandidate):
        raise TypeError("candidate must be a GovernedExpectedGoalsCandidate")
    if not isinstance(candidate_id, str) or not candidate_id.strip():
        raise ValueError("candidate_id must be a non-empty string")
    if candidate.forecasting_authorized or candidate.production_authorized:
        raise PermissionError("holdout candidate must not be forecasting or production authorized")
    if candidate.evaluation_authorized:
        raise ValueError("holdout candidate must not pre-authorize evaluation")
    if candidate_id not in plan.candidate_ids:
        raise ValueError("candidate_id is not included in the preregistered candidate family")

    expected_artifacts = dict(plan.candidate_artifact_fingerprints)
    if expected_artifacts.get(candidate_id) != candidate.artifact_fingerprint:
        raise ValueError("candidate artifact does not match the preregistered fingerprint")
    if plan.primary_metric not in {"log_loss", "brier_score"}:
        raise ValueError("unsupported preregistered primary metric")
    if plan.metric_direction != "lower_is_better":
        raise ValueError("expected-goals holdout requires lower-is-better metric direction")

    start = datetime.fromisoformat(plan.holdout_start_utc.replace("Z", "+00:00"))
    end = datetime.fromisoformat(plan.holdout_end_utc.replace("Z", "+00:00"))
    if candidate.fit_cutoff_utc >= start:
        raise ValueError("candidate fit cutoff must precede the preregistered holdout window")

    def evaluate(dataset: ProtectedHoldoutDataset, registered_plan: PreregisteredEvaluationPlan) -> dict:
        if not isinstance(dataset, ProtectedHoldoutDataset):
            raise TypeError("protected loader must return ProtectedHoldoutDataset")
        if dataset.dataset_fingerprint != registered_plan.dataset_fingerprint:
            raise ValueError("protected holdout dataset fingerprint does not match preregistration")
        for row in dataset.records:
            kickoff = row.kickoff_utc
            if kickoff.tzinfo is None or kickoff.utcoffset() is None:
                raise ValueError(f"holdout fixture {row.match_id} has a naive kickoff")
            if kickoff < start or kickoff >= end:
                raise ValueError(
                    f"holdout fixture {row.match_id} falls outside the preregistered window"
                )
        report = evaluate_expected_goals_holdout(
            candidate,
            dataset.records,
            evaluation_cutoff_utc=end,
            minimum_rows=registered_plan.minimum_holdout_rows,
        )
        return {
            **report,
            "preregistration_plan_id": registered_plan.plan_id,
            "preregistration_plan_fingerprint": registered_plan.plan_fingerprint,
            "candidate_id": candidate_id,
            "candidate_artifact_fingerprint": candidate.artifact_fingerprint,
            "protected_dataset_fingerprint": dataset.dataset_fingerprint,
            "primary_metric": registered_plan.primary_metric,
            "status": "preregistered_chronological_holdout_evaluation_only",
            "promotion_eligible": False,
            "forecasting_authorized": False,
            "production_authorized": False,
        }

    return run_preregistered_holdout_evaluation(
        ledger, plan, load_holdout=load_holdout, evaluate=evaluate
    )

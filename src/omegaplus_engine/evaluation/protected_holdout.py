"""Fail-closed execution boundary for pre-registered protected holdout evaluation.

The holdout loader is deliberately a zero-argument callable: it is not invoked
until the complete append-only ledger has been verified and the exact plan has
been found in that ledger. This is an application boundary, not proof that a
caller has never inspected the holdout through another route.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from typing import Callable, TypeVar

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.evaluation.preregistered_plan import PreregisteredEvaluationPlan
from omegaplus_engine.evaluation.preregistration_ledger import PreregistrationLedger
from omegaplus_engine.evaluation.expected_goals_holdout import evaluate_expected_goals_holdout
from omegaplus_engine.models.governed_expected_goals import GovernedExpectedGoalsCandidate

T = TypeVar("T")
R = TypeVar("R")


@dataclass(frozen=True, slots=True)
class ProtectedHoldoutDataset:
    """An immutable batch whose fingerprint is recomputed from canonical match rows."""

    dataset_fingerprint: str
    records: tuple[MatchRecord, ...]

    @staticmethod
    def compute_fingerprint(records: tuple[MatchRecord, ...]) -> str:
        """Return the canonical SHA-256 digest for this protected record schema."""
        if not isinstance(records, tuple) or not records:
            raise ValueError("protected holdout records must be a non-empty tuple")
        rows = []
        seen: set[str] = set()
        for row in records:
            if not isinstance(row, MatchRecord):
                raise ValueError("protected holdout records must contain only MatchRecord values")
            if not isinstance(row.match_id, str) or not row.match_id.strip() or row.match_id in seen:
                raise ValueError("protected holdout records require unique non-empty match IDs")
            seen.add(row.match_id)
            for field, value in (
                ("kickoff_utc", row.kickoff_utc),
                ("retrieved_at_utc", row.retrieved_at_utc),
            ):
                if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                    raise ValueError(f"protected record {row.match_id} has invalid {field}")
            if row.retrieved_at_utc.astimezone(timezone.utc) < row.kickoff_utc.astimezone(timezone.utc):
                raise ValueError(f"protected record {row.match_id} was retrieved before kickoff")
            for field in ("competition", "home_team", "away_team", "source"):
                value = getattr(row, field)
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"protected record {row.match_id} has invalid {field}")
            for field in ("home_goals", "away_goals"):
                value = getattr(row, field)
                if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                    raise ValueError(f"protected record {row.match_id} has invalid {field}")
            rows.append({
                "match_id": row.match_id,
                "kickoff_utc": row.kickoff_utc.astimezone(timezone.utc).isoformat(),
                "competition": row.competition,
                "home_team": row.home_team,
                "away_team": row.away_team,
                "home_goals": row.home_goals,
                "away_goals": row.away_goals,
                "source": row.source,
                "retrieved_at_utc": row.retrieved_at_utc.astimezone(timezone.utc).isoformat(),
            })
        rows.sort(key=lambda item: item["match_id"])
        payload = {
            "schema": "omegaplus-protected-match-records-v1",
            "records": rows,
        }
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False,
        )
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def __post_init__(self) -> None:
        if not isinstance(self.dataset_fingerprint, str) or len(self.dataset_fingerprint) != 64:
            raise ValueError("protected dataset fingerprint must be a SHA-256 hex digest")
        if any(ch not in "0123456789abcdef" for ch in self.dataset_fingerprint):
            raise ValueError("protected dataset fingerprint must be lowercase SHA-256 hex")
        actual = self.compute_fingerprint(self.records)
        if actual != self.dataset_fingerprint:
            raise ValueError("protected dataset fingerprint does not match canonical records")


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
    if candidate.training_authorized is not True:
        raise PermissionError("candidate must retain its explicit training authorization")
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

    expected_artifact_fingerprint = expected_artifacts[candidate_id]

    def evaluate(dataset: ProtectedHoldoutDataset, registered_plan: PreregisteredEvaluationPlan) -> dict:
        # The loader is caller-controlled; recheck the candidate after it returns
        # to prevent mutation between the initial artifact check and scoring.
        if candidate.artifact_fingerprint != expected_artifact_fingerprint:
            raise ValueError("candidate artifact changed after preregistration verification")
        if candidate.forecasting_authorized or candidate.production_authorized or candidate.evaluation_authorized:
            raise PermissionError("candidate authorization state changed before evaluation")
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

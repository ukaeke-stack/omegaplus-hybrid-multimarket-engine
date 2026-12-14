"""Human-gated preparation of frozen validation experiments from hypotheses.

This module may register an experiment manifest after explicit human approval.
It does not run evaluation, mutate candidates, or authorize production promotion.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence

from omegaplus_engine.strategy.contracts import ExperimentManifest, StrategyCandidate
from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.registry import ExperimentRegistry


def prepare_approved_hypothesis_validation(
    hypothesis_registry: ResearchHypothesisRegistry,
    experiment_registry: ExperimentRegistry,
    hypothesis_id: str,
    candidate: StrategyCandidate,
    *,
    dataset_fingerprint: str,
    feature_version: str,
    fit_cutoff_utc: datetime,
    evaluation_windows: Sequence[tuple[datetime, datetime]],
    fold_fit_cutoffs_utc: Sequence[datetime],
    benchmark_ids: Sequence[str],
    metric_names: Sequence[str],
    holdout_id: str,
    policy_version: str,
    registered_at_utc: datetime | None = None,
) -> dict:
    """Register a frozen validation manifest only for an approved hypothesis.

    The supplied candidate must exactly match the candidate and market named
    by the persisted hypothesis. The human approval event is included in the
    returned provenance receipt. Repeated calls are idempotent because the
    experiment manifest has a deterministic identity.

    Registering a manifest is not evaluation: no fitting, scoring, candidate
    mutation, promotion, deployment, or wagering is performed here.
    """
    if not isinstance(hypothesis_registry, ResearchHypothesisRegistry):
        raise ValueError("hypothesis_registry must be a ResearchHypothesisRegistry")
    if not isinstance(experiment_registry, ExperimentRegistry):
        raise ValueError("experiment_registry must be an ExperimentRegistry")
    if not isinstance(candidate, StrategyCandidate):
        raise ValueError("candidate must be a StrategyCandidate")
    if not isinstance(hypothesis_id, str) or not hypothesis_id.strip():
        raise ValueError("hypothesis_id must be non-empty")

    record = hypothesis_registry.get(hypothesis_id)
    if record["current_status"] != "approved_for_validation":
        raise ValueError("hypothesis must have explicit human approval before validation preparation")
    approval = record["events"][-1]
    if approval["status"] != "approved_for_validation":
        raise ValueError("latest hypothesis event is not an approval")
    actor = approval["actor"]
    if not isinstance(actor, str) or not actor.strip() or actor.strip().casefold() == "system":
        raise ValueError("validation preparation requires a named human approval")
    approved_at = datetime.fromisoformat(approval["occurred_at_utc"].replace("Z", "+00:00"))

    proposal = record["proposal"]
    if candidate.candidate_id != proposal["candidate_id"]:
        raise ValueError("candidate_id does not match the approved hypothesis")
    if candidate.market_id != proposal["market_id"]:
        raise ValueError("candidate market does not match the approved hypothesis")

    registered_at = registered_at_utc or datetime.now(timezone.utc)
    if not isinstance(registered_at, datetime) or registered_at.tzinfo is None or registered_at.utcoffset() is None:
        raise ValueError("registered_at_utc must be timezone-aware")
    if registered_at.astimezone(timezone.utc) < approved_at:
        raise ValueError("experiment registration cannot precede human approval")

    metrics = tuple(metric_names)
    if not {"brier_score", "log_loss"}.issubset(set(metrics)):
        raise ValueError("validation protocol must pre-register brier_score and log_loss")
    benchmarks = tuple(benchmark_ids)
    if "league_prevalence" not in benchmarks:
        raise ValueError("validation protocol must include the league_prevalence benchmark")

    manifest = ExperimentManifest(
        candidate=candidate,
        dataset_fingerprint=dataset_fingerprint,
        feature_version=feature_version,
        fit_cutoff_utc=fit_cutoff_utc,
        evaluation_windows=tuple(evaluation_windows),
        benchmark_ids=benchmarks,
        metric_names=metrics,
        holdout_id=holdout_id,
        policy_version=policy_version,
        fold_fit_cutoffs_utc=tuple(fold_fit_cutoffs_utc),
    )
    experiment_id = experiment_registry.register(manifest, created_at_utc=registered_at)
    stored = experiment_registry.get(experiment_id)
    if stored["manifest"] != manifest.to_dict():
        raise ValueError("persisted validation manifest differs from the frozen protocol")

    return {
        "hypothesis_id": hypothesis_id,
        "hypothesis_approval_event_id": approval["event_id"],
        "human_approver": actor,
        "approved_at_utc": approval["occurred_at_utc"],
        "experiment_id": experiment_id,
        "manifest": manifest.to_dict(),
        "status": "prepared_for_validation",
        "evaluation_started": False,
        "candidate_modified": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "wagering_authorized": False,
    }

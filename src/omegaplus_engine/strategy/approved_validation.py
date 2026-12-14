"""Human-gated preparation of frozen validation experiments from hypotheses.

This module may register an experiment manifest after explicit human approval.
It does not run evaluation, mutate candidates, or authorize production promotion.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence
import re

from omegaplus_engine.data.ingest import fingerprint_match_records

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

    if not isinstance(dataset_fingerprint, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", dataset_fingerprint):
        raise ValueError("dataset_fingerprint must be a canonical sha256 digest")
    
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
        research_hypothesis_id=hypothesis_id,
        approval_event_id=approval["event_id"],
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


def run_approved_hypothesis_validation(
    hypothesis_registry: ResearchHypothesisRegistry,
    experiment_registry: ExperimentRegistry,
    hypothesis_id: str,
    manifest: ExperimentManifest,
    matches,
    folds,
    *,
    benchmark_id_map: dict[str, str],
    evaluated_at_utc: datetime,
    champion: StrategyCandidate | None = None,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    bootstrap_iterations: int = 2000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
) -> dict:
    """Execute the existing leakage-aware evaluator behind the human approval gate.

    The registry's immutable manifest and current approval are rechecked at
    execution time. A canonical digest of the exact supplied MatchRecord values
    is compared with the frozen manifest before any evaluation evidence is
    written. This binds the supplied records and their declared source metadata;
    it does not independently authenticate the upstream provider or prove that
    the source itself was truthful. Evaluation remains research-only.
    """
    from omegaplus_engine.strategy.evaluation import EvaluationFold
    from omegaplus_engine.strategy.experiment import evaluate_registered_experiment

    if not isinstance(hypothesis_registry, ResearchHypothesisRegistry):
        raise ValueError("hypothesis_registry must be a ResearchHypothesisRegistry")
    if not isinstance(experiment_registry, ExperimentRegistry):
        raise ValueError("experiment_registry must be an ExperimentRegistry")
    if not isinstance(evaluated_at_utc, datetime) or evaluated_at_utc.tzinfo is None or evaluated_at_utc.utcoffset() is None:
        raise ValueError("evaluated_at_utc must be timezone-aware")

    hypothesis = hypothesis_registry.get(hypothesis_id)
    if hypothesis["current_status"] != "approved_for_validation":
        raise ValueError("hypothesis is not currently approved for validation")
    if not isinstance(manifest, ExperimentManifest):
        raise ValueError("manifest must be an ExperimentManifest")
    approval = hypothesis["events"][-1]
    if approval["status"] != "approved_for_validation" or approval["actor"].strip().casefold() == "system":
        raise ValueError("latest hypothesis event is not an explicit human approval")
    if (manifest.research_hypothesis_id != hypothesis_id
            or manifest.approval_event_id != approval["event_id"]):
        raise ValueError("manifest is not bound to this hypothesis approval event")
    if manifest.candidate.candidate_id != hypothesis["proposal"]["candidate_id"]:
        raise ValueError("manifest candidate does not match the approved hypothesis")
    if manifest.candidate.market_id != hypothesis["proposal"]["market_id"]:
        raise ValueError("manifest market does not match the approved hypothesis")

    try:
        stored = experiment_registry.get(manifest.experiment_id)
    except KeyError as exc:
        raise ValueError("supplied manifest is not the immutable registered manifest") from exc
    if stored["manifest"] != manifest.to_dict():
        raise ValueError("supplied manifest differs from the immutable registered manifest")
    if stored["status"] != "proposed":
        raise ValueError("only a proposed experiment can begin validation")
    approved_at = datetime.fromisoformat(approval["occurred_at_utc"].replace("Z", "+00:00"))
    registered_at = datetime.fromisoformat(stored["created_at_utc"].replace("Z", "+00:00"))
    evaluated_at = evaluated_at_utc.astimezone(timezone.utc)
    if registered_at < approved_at or evaluated_at < registered_at:
        raise ValueError("validation chronology predates approval or experiment registration")

    normalized_folds = tuple(folds)
    if any(not isinstance(fold, EvaluationFold) for fold in normalized_folds):
        raise ValueError("folds must contain only EvaluationFold values")
    if len(normalized_folds) != len(manifest.evaluation_windows):
        raise ValueError("fold count differs from the frozen manifest")
    for index, fold in enumerate(normalized_folds):
        start, end = (value.astimezone(timezone.utc) for value in manifest.evaluation_windows[index])
        if (fold.evaluation_start_utc != start or fold.evaluation_end_utc != end
                or fold.fit_cutoff_utc != manifest.fold_fit_cutoffs_utc[index]):
            raise ValueError("evaluation folds differ from the frozen manifest")

    match_records = tuple(matches)
    actual_fingerprint = fingerprint_match_records(match_records)
    if actual_fingerprint != manifest.dataset_fingerprint:
        raise ValueError("supplied MatchRecord dataset fingerprint differs from the frozen manifest")

    result = evaluate_registered_experiment(
        experiment_registry, manifest, match_records, normalized_folds,
        benchmark_id_map=benchmark_id_map,
        evaluated_at_utc=evaluated_at,
        champion=champion,
        minimum_total_samples=minimum_total_samples,
        minimum_samples_per_fold=minimum_samples_per_fold,
        bootstrap_iterations=bootstrap_iterations,
        confidence_level=confidence_level,
        bootstrap_seed=bootstrap_seed,
    )
    return {
        **result,
        "hypothesis_id": hypothesis_id,
        "human_approval_event_id": approval["event_id"],
        "human_approver": approval["actor"],
        "status": "evaluated_research_only",
        "promotion_eligible": False,
        "deployment_authorized": False,
        "wagering_authorized": False,
    }

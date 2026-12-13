"""Pre-register, evaluate, and persist a strategy cohort as one auditable workflow.
This orchestration layer records manifests before evaluation and persists paired
fold comparisons before moving an experiment to evaluated. It never promotes.
"""
from __future__ import annotations
from datetime import datetime
from typing import Iterable, Sequence
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold, evaluate_candidate_cohort
from omegaplus_engine.strategy.registry import ExperimentRegistry


def run_registered_candidate_cohort(
    candidates: Sequence[StrategyCandidate],
    matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold],
    registry: ExperimentRegistry,
    *,
    dataset_fingerprint: str,
    feature_version: str,
    fit_cutoff_utc: datetime,
    holdout_id: str,
    policy_version: str,
    champion: StrategyCandidate | None = None,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    bootstrap_iterations: int = 5000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
) -> dict:
    """Register every candidate before evaluation; persist every paired fold."""
    cohort, windows, records = tuple(candidates), tuple(folds), tuple(matches)
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    if not cohort or any(not isinstance(item, StrategyCandidate) for item in cohort):
        raise ValueError("candidates must contain at least one StrategyCandidate")
    if not windows or any(not isinstance(item, EvaluationFold) for item in windows):
        raise ValueError("folds must contain at least one EvaluationFold")
    if any(item.market_id != cohort[0].market_id for item in cohort):
        raise ValueError("all candidates in a cohort must use the same market")
    if champion is not None and champion.market_id != cohort[0].market_id:
        raise ValueError("champion and candidates must use the same market")
    benchmark_ids = ("league_prevalence",) + ((champion.candidate_id,) if champion else ())
    manifests = tuple(
        ExperimentManifest(
            candidate=item, dataset_fingerprint=dataset_fingerprint,
            feature_version=feature_version, fit_cutoff_utc=fit_cutoff_utc,
            evaluation_windows=tuple((fold.evaluation_start_utc, fold.evaluation_end_utc) for fold in windows),
            fold_fit_cutoffs_utc=tuple(fold.fit_cutoff_utc for fold in windows),
            benchmark_ids=benchmark_ids, metric_names=("brier_score", "log_loss"),
            holdout_id=holdout_id, policy_version=policy_version,
        ) for item in cohort
    )
    # If evaluation fails, pre-registered rows remain proposed and auditable.
    for manifest in manifests:
        registry.register(manifest)
    result = evaluate_candidate_cohort(
        cohort, records, windows, champion=champion,
        minimum_total_samples=minimum_total_samples,
        minimum_samples_per_fold=minimum_samples_per_fold,
        bootstrap_iterations=bootstrap_iterations,
        confidence_level=confidence_level, bootstrap_seed=bootstrap_seed,
    )
    for manifest, evaluation in zip(manifests, result["candidate_evaluations"]):
        for index, fold_result in enumerate(evaluation["folds"]):
            metrics = fold_result["metrics"]
            pairs = [("league_prevalence", "league_prevalence")]
            if champion is not None:
                pairs.append((champion.candidate_id, "champion"))
            for benchmark_id, key in pairs:
                candidate_metrics, benchmark_metrics = metrics["candidate"], metrics[key]
                registry.record_fold_comparison(
                    manifest.experiment_id,
                    FoldComparison(
                        fold_index=index, benchmark_id=benchmark_id,
                        sample_size=fold_result["evaluation_sample_size"],
                        candidate_log_loss=candidate_metrics["log_loss"],
                        candidate_brier_score=candidate_metrics["brier_score"],
                        benchmark_log_loss=benchmark_metrics["log_loss"],
                        benchmark_brier_score=benchmark_metrics["brier_score"],
                        evaluated_at_utc=datetime.fromisoformat(
                            fold_result["evaluation_end_utc"].replace("Z", "+00:00")
                        ),
                    ),
                )
        registry.record_event(
            manifest.experiment_id, "evaluated", actor="strategy_research_runner",
            note="All pre-registered fold and benchmark comparisons persisted.",
        )
    return {
        **result, "experiment_ids": [item.experiment_id for item in manifests],
        "registry_status": "evaluated", "promotion_eligible": False,
        "deployment_authorized": False,
    }

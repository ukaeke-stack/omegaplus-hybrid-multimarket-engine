"""Pre-register and evaluate candidate cohorts with durable per-candidate evidence."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Iterable, Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold, evaluate_candidate_cohort
from omegaplus_engine.strategy.registry import ExperimentRegistry


def run_registered_candidate_cohort(
    candidates: Sequence[StrategyCandidate], matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold], registry: ExperimentRegistry, *,
    dataset_fingerprint: str, feature_version: str, fit_cutoff_utc: datetime,
    holdout_id: str, policy_version: str, evaluated_at_utc: datetime,
    champion: StrategyCandidate | None = None, minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1, bootstrap_iterations: int = 5000,
    confidence_level: float = 0.95, bootstrap_seed: int = 1729,
) -> dict:
    """Register the entire cohort before evaluation and persist full evidence.

    All candidates share the same frozen dataset, feature version, fold plan,
    benchmark set and policy. A stable evaluated_at_utc makes exact retries safe.
    """
    cohort, normalized_folds, records = tuple(candidates), tuple(folds), tuple(matches)
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    if not cohort or any(not isinstance(item, StrategyCandidate) for item in cohort):
        raise ValueError("candidates must contain at least one StrategyCandidate")
    if len({item.candidate_id for item in cohort}) != len(cohort):
        raise ValueError("candidate cohort must not contain duplicate IDs")
    if any(item.market_id != cohort[0].market_id for item in cohort):
        raise ValueError("all candidates in a cohort must use the same market")
    if champion is not None and champion.market_id != cohort[0].market_id:
        raise ValueError("champion and candidates must use the same market")
    if not normalized_folds or any(not isinstance(fold, EvaluationFold) for fold in normalized_folds):
        raise ValueError("folds must contain at least one EvaluationFold")
    if not isinstance(evaluated_at_utc, datetime) or evaluated_at_utc.tzinfo is None:
        raise ValueError("evaluated_at_utc must be timezone-aware")
    evaluated_at = evaluated_at_utc.astimezone(timezone.utc)
    if evaluated_at < max(fold.evaluation_end_utc for fold in normalized_folds):
        raise ValueError("evaluation timestamp precedes a registered evaluation window end")
    if normalized_folds[0].fit_cutoff_utc != fit_cutoff_utc.astimezone(timezone.utc):
        raise ValueError("fit_cutoff_utc must match the first fold cutoff")
    benchmark_ids = ("league_prevalence",) + ((champion.candidate_id,) if champion else ())
    manifests = tuple(
        ExperimentManifest(
            candidate=item, dataset_fingerprint=dataset_fingerprint, feature_version=feature_version,
            fit_cutoff_utc=fit_cutoff_utc,
            evaluation_windows=tuple((fold.evaluation_start_utc, fold.evaluation_end_utc) for fold in normalized_folds),
            fold_fit_cutoffs_utc=tuple(fold.fit_cutoff_utc for fold in normalized_folds),
            benchmark_ids=benchmark_ids, metric_names=("brier_score", "log_loss"),
            holdout_id=holdout_id, policy_version=policy_version,
        ) for item in cohort
    )
    # Registration happens before fitting; failures leave immutable proposed experiments.
    for manifest in manifests:
        registry.register(manifest)
    result = evaluate_candidate_cohort(
        cohort, records, normalized_folds, champion=champion,
        minimum_total_samples=minimum_total_samples, minimum_samples_per_fold=minimum_samples_per_fold,
        bootstrap_iterations=bootstrap_iterations, confidence_level=confidence_level, bootstrap_seed=bootstrap_seed,
    )
    comparison_ids, artifact_ids = {}, {}
    ranking_by_candidate = {row["candidate_id"]: row for row in result["ranking"]}
    cohort_context = {
        "cohort_fingerprint": result["evidence_fingerprint"],
        "ranking": result["ranking"],
        "familywise_adjusted_confidence_level": result["familywise_adjusted_confidence_level"],
        "comparison_count": result["comparison_count"],
    }
    for manifest, candidate_result in zip(manifests, result["candidate_evaluations"]):
        candidate_id = manifest.candidate.candidate_id
        benchmark_pairs = [("league_prevalence", "league_prevalence")]
        if champion is not None:
            benchmark_pairs.append((champion.candidate_id, "champion"))
        ids = []
        for fold_index, fold_result in enumerate(candidate_result["folds"]):
            metrics = fold_result["metrics"]
            for benchmark_id, evaluator_key in benchmark_pairs:
                left, right = metrics["candidate"], metrics[evaluator_key]
                ids.append(registry.record_fold_comparison(
                    manifest.experiment_id, FoldComparison(
                        fold_index=fold_index, benchmark_id=benchmark_id,
                        sample_size=int(left["sample_size"]),
                        candidate_log_loss=float(left["log_loss"]),
                        candidate_brier_score=float(left["brier_score"]),
                        benchmark_log_loss=float(right["log_loss"]),
                        benchmark_brier_score=float(right["brier_score"]),
                        evaluated_at_utc=evaluated_at,
                    ),
                ))
        artifact = {key: value for key, value in candidate_result.items() if key != "evidence_fingerprint"}
        artifact["cohort_context"] = cohort_context
        artifact["cohort_rank"] = ranking_by_candidate[candidate_id]["rank"]
        artifact["evidence_fingerprint"] = "sha256:" + hashlib.sha256(
            json.dumps(artifact, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        artifact_ids[candidate_id] = registry.record_evaluation_artifact(
            manifest.experiment_id, artifact, recorded_at_utc=evaluated_at
        )
        registry.record_event(
            manifest.experiment_id, "evaluated", actor="strategy_research_runner",
            note=f"Cohort evidence {result['evidence_fingerprint']} persisted; research only.",
            occurred_at_utc=evaluated_at,
        )
        comparison_ids[candidate_id] = ids
    return {**result, "experiment_ids": [item.experiment_id for item in manifests],
            "comparison_ids": comparison_ids, "artifact_ids": artifact_ids,
            "registry_status": "evaluated_research_only",
            "promotion_eligible": False, "deployment_authorized": False}

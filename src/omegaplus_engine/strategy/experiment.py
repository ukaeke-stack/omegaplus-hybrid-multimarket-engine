"""Orchestrate a pre-registered rolling-origin experiment and persist its evidence."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Iterable, Mapping, Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.evaluation import (
    EvaluationFold, evaluate_candidate_cohort, evaluate_rolling_origin,
)
from omegaplus_engine.strategy.registry import ExperimentRegistry


def evaluate_registered_experiment(
    registry: ExperimentRegistry, manifest: ExperimentManifest,
    matches: Iterable[MatchRecord], folds: Sequence[EvaluationFold], *,
    benchmark_id_map: Mapping[str, str], evaluated_at_utc: datetime,
    result_available_at_utc_by_match_id: Mapping[str, datetime],
    champion: StrategyCandidate | None = None, minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1, bootstrap_iterations: int = 2000,
    confidence_level: float = 0.95, bootstrap_seed: int = 1729,
) -> dict:
    """Evaluate, persist fold comparisons and full evidence, then mark evaluated.

    benchmark_id_map maps evaluator keys (league_prevalence and optional champion)
    to the benchmark IDs frozen in the manifest. Reuse evaluated_at_utc on retries
    so append-only fold comparisons remain idempotent.
    """
    if not isinstance(registry, ExperimentRegistry) or not isinstance(manifest, ExperimentManifest):
        raise ValueError("registry and manifest must use their canonical types")
    if not isinstance(evaluated_at_utc, datetime) or evaluated_at_utc.tzinfo is None:
        raise ValueError("evaluated_at_utc must be timezone-aware")
    evaluated_at = evaluated_at_utc.astimezone(timezone.utc)
    normalized_folds = tuple(folds)
    if len(normalized_folds) != len(manifest.evaluation_windows) or not normalized_folds:
        raise ValueError("fold count must match the non-empty pre-registered evaluation windows")
    for index, (fold, window) in enumerate(zip(normalized_folds, manifest.evaluation_windows)):
        start, end = (value.astimezone(timezone.utc) for value in window)
        if fold.evaluation_start_utc != start or fold.evaluation_end_utc != end:
            raise ValueError(f"fold {index} does not match its pre-registered evaluation window")
        if fold.fit_cutoff_utc != manifest.fold_fit_cutoffs_utc[index]:
            raise ValueError(f"fold {index} fit cutoff does not match its pre-registered cutoff")
        if evaluated_at < end:
            raise ValueError(f"evaluation timestamp precedes fold {index} evaluation end")
    expected_keys = {"league_prevalence"} | ({"champion"} if champion is not None else set())
    if not isinstance(benchmark_id_map, Mapping) or set(benchmark_id_map) != expected_keys:
        raise ValueError("benchmark_id_map must map exactly the active evaluator benchmarks")
    if benchmark_id_map.get("league_prevalence") != "league_prevalence":
        raise ValueError("league_prevalence benchmark must retain its canonical benchmark ID")
    if champion is not None and benchmark_id_map.get("champion") != champion.candidate_id:
        raise ValueError("champion benchmark ID must match the frozen champion candidate")
    if champion is not None and champion.candidate_id == manifest.candidate.candidate_id:
        raise ValueError("champion must be distinct from the registered research candidate")
    if len(set(benchmark_id_map.values())) != len(manifest.benchmark_ids) or set(benchmark_id_map.values()) != set(manifest.benchmark_ids):
        raise ValueError("benchmark_id_map must cover every pre-registered benchmark exactly once")
    if not {"brier_score", "log_loss"}.issubset(set(manifest.metric_names)):
        raise ValueError("manifest must pre-register both brier_score and log_loss")
    registry.register(manifest)
    if registry.get(manifest.experiment_id)["manifest"] != manifest.to_dict():
        raise ValueError("registered manifest differs from the supplied experiment")
    evidence = evaluate_rolling_origin(
        manifest.candidate, tuple(matches), normalized_folds,
        result_available_at_utc_by_match_id=result_available_at_utc_by_match_id, champion=champion,
        minimum_total_samples=minimum_total_samples, minimum_samples_per_fold=minimum_samples_per_fold,
        bootstrap_iterations=bootstrap_iterations, confidence_level=confidence_level, bootstrap_seed=bootstrap_seed,
    )
    comparison_ids = []
    for fold_index, fold_result in enumerate(evidence["folds"]):
        metrics = fold_result["metrics"]
        for evaluator_key, registered_id in benchmark_id_map.items():
            candidate_metrics, benchmark_metrics = metrics["candidate"], metrics[evaluator_key]
            comparison = FoldComparison(
                fold_index=fold_index, benchmark_id=registered_id,
                sample_size=int(candidate_metrics["sample_size"]),
                candidate_log_loss=float(candidate_metrics["log_loss"]),
                candidate_brier_score=float(candidate_metrics["brier_score"]),
                benchmark_log_loss=float(benchmark_metrics["log_loss"]),
                benchmark_brier_score=float(benchmark_metrics["brier_score"]),
                evaluated_at_utc=evaluated_at,
            )
            comparison_ids.append(registry.record_fold_comparison(manifest.experiment_id, comparison))
    artifact_id = registry.record_evaluation_artifact(manifest.experiment_id, evidence, recorded_at_utc=evaluated_at)
    registry.record_event(
        manifest.experiment_id, "evaluated", actor="evaluation_runner",
        note=f"Evidence {evidence['evidence_fingerprint']} persisted; research only.",
        occurred_at_utc=evaluated_at,
    )
    return {"experiment_id": manifest.experiment_id, "comparison_ids": comparison_ids,
            "artifact_id": artifact_id, "evidence": evidence,
            "status": "evaluated_research_only", "promotion_eligible": False}



def evaluate_registered_cohort(
    registry: ExperimentRegistry,
    candidates: Sequence[StrategyCandidate],
    matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold],
    *,
    dataset_fingerprint: str,
    feature_version: str,
    holdout_id: str,
    policy_version: str,
    benchmark_id_map: Mapping[str, str],
    evaluated_at_utc: datetime,
    result_available_at_utc_by_match_id: Mapping[str, datetime],
    champion: StrategyCandidate | None = None,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    bootstrap_iterations: int = 5000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
) -> dict:
    """Pre-register and persist a multiple-candidate research cohort.

    Family-wise adjusted comparisons are computed once across the complete
    cohort. Every candidate gets its own immutable manifest, fold comparisons,
    and evidence artifact containing its ranking row and cohort fingerprint.
    Evaluation failures leave all registered experiments in proposed state.
    """
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    cohort, normalized_folds, records = tuple(candidates), tuple(folds), tuple(matches)
    if not cohort or any(not isinstance(item, StrategyCandidate) for item in cohort):
        raise ValueError("candidates must contain at least one StrategyCandidate")
    if not normalized_folds or any(not isinstance(item, EvaluationFold) for item in normalized_folds):
        raise ValueError("folds must contain at least one EvaluationFold")
    if not isinstance(evaluated_at_utc, datetime) or evaluated_at_utc.tzinfo is None or evaluated_at_utc.utcoffset() is None:
        raise ValueError("evaluated_at_utc must be timezone-aware")
    evaluated_at = evaluated_at_utc.astimezone(timezone.utc)
    market_id = cohort[0].market_id
    if any(item.market_id != market_id for item in cohort):
        raise ValueError("all candidates in a cohort must use the same market")
    if champion is not None and champion.market_id != market_id:
        raise ValueError("champion and candidates must use the same market")
    if len({item.candidate_id for item in cohort}) != len(cohort):
        raise ValueError("candidate cohort must not contain duplicate candidate IDs")
    expected_keys = {"league_prevalence"} | ({"champion"} if champion is not None else set())
    if not isinstance(benchmark_id_map, Mapping) or set(benchmark_id_map) != expected_keys:
        raise ValueError("benchmark_id_map must map exactly the active evaluator benchmarks")
    if benchmark_id_map.get("league_prevalence") != "league_prevalence":
        raise ValueError("league_prevalence benchmark must retain its canonical benchmark ID")
    if champion is not None and benchmark_id_map.get("champion") != champion.candidate_id:
        raise ValueError("champion benchmark ID must match the frozen champion candidate")
    if champion is not None and champion.candidate_id in {item.candidate_id for item in cohort}:
        raise ValueError("champion must be distinct from every research cohort candidate")
    registered_benchmarks = tuple(benchmark_id_map.values())
    if len(set(registered_benchmarks)) != len(registered_benchmarks):
        raise ValueError("benchmark IDs must be unique")
    manifests = tuple(
        ExperimentManifest(
            candidate=item,
            dataset_fingerprint=dataset_fingerprint,
            feature_version=feature_version,
            fit_cutoff_utc=normalized_folds[0].fit_cutoff_utc,
            evaluation_windows=tuple(
                (fold.evaluation_start_utc, fold.evaluation_end_utc) for fold in normalized_folds
            ),
            benchmark_ids=registered_benchmarks,
            metric_names=("brier_score", "log_loss"),
            holdout_id=holdout_id,
            policy_version=policy_version,
            fold_fit_cutoffs_utc=tuple(fold.fit_cutoff_utc for fold in normalized_folds),
        )
        for item in cohort
    )
    if evaluated_at < normalized_folds[-1].evaluation_end_utc:
        raise ValueError("evaluation timestamp precedes the final fold evaluation end")

    # Freeze the entire cohort before fitting or scoring any candidate.
    for manifest in manifests:
        registry.register(manifest)
        registered = registry.get(manifest.experiment_id)
        if registered["manifest"] != manifest.to_dict():
            raise ValueError("registered manifest differs from the supplied experiment")
        registered_at = datetime.fromisoformat(registered["created_at_utc"].replace("Z", "+00:00"))
        if evaluated_at < registered_at:
            raise ValueError("evaluation timestamp precedes experiment registration")

    cohort_evidence = evaluate_candidate_cohort(
        cohort, records, normalized_folds,
        result_available_at_utc_by_match_id=result_available_at_utc_by_match_id, champion=champion,
        minimum_total_samples=minimum_total_samples,
        minimum_samples_per_fold=minimum_samples_per_fold,
        bootstrap_iterations=bootstrap_iterations,
        confidence_level=confidence_level,
        bootstrap_seed=bootstrap_seed,
    )
    ranking_by_id = {row["candidate_id"]: row for row in cohort_evidence["ranking"]}
    comparison_ids_by_experiment = {}
    artifact_ids_by_experiment = {}

    for manifest, evaluation in zip(manifests, cohort_evidence["candidate_evaluations"]):
        comparison_ids = []
        for fold_index, fold_result in enumerate(evaluation["folds"]):
            metrics = fold_result["metrics"]
            for evaluator_key, registered_id in benchmark_id_map.items():
                candidate_metrics = metrics["candidate"]
                benchmark_metrics = metrics[evaluator_key]
                comparison_ids.append(registry.record_fold_comparison(
                    manifest.experiment_id,
                    FoldComparison(
                        fold_index=fold_index,
                        benchmark_id=registered_id,
                        sample_size=int(candidate_metrics["sample_size"]),
                        candidate_log_loss=float(candidate_metrics["log_loss"]),
                        candidate_brier_score=float(candidate_metrics["brier_score"]),
                        benchmark_log_loss=float(benchmark_metrics["log_loss"]),
                        benchmark_brier_score=float(benchmark_metrics["brier_score"]),
                        evaluated_at_utc=evaluated_at,
                    ),
                ))
        artifact_payload = {
            **evaluation,
            "candidate_ids": list(cohort_evidence["candidate_ids"]),
            "ranking": [ranking_by_id[item.candidate_id] for item in cohort],
            "familywise_adjusted_confidence_level": cohort_evidence["familywise_adjusted_confidence_level"],
            "comparison_count": cohort_evidence["comparison_count"],
            "cohort_evidence_fingerprint": cohort_evidence["evidence_fingerprint"],
            "promotion_eligible": False,
            "status": "registered_cohort_research_only",
        }
        artifact_payload["evidence_fingerprint"] = "sha256:" + hashlib.sha256(
            json.dumps(artifact_payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
        ).hexdigest()
        artifact_id = registry.record_evaluation_artifact(
            manifest.experiment_id, artifact_payload, recorded_at_utc=evaluated_at
        )
        comparison_ids_by_experiment[manifest.experiment_id] = comparison_ids
        artifact_ids_by_experiment[manifest.experiment_id] = artifact_id

    # Only advance lifecycle states after every candidate has complete evidence.
    for manifest in manifests:
        registry.record_event(
            manifest.experiment_id,
            "evaluated",
            actor="cohort_evaluation_runner",
            note=f"Family-wise cohort evidence {cohort_evidence['evidence_fingerprint']} persisted; research only.",
            occurred_at_utc=evaluated_at,
        )

    return {
        **cohort_evidence,
        "experiment_ids": [item.experiment_id for item in manifests],
        "comparison_ids_by_experiment": comparison_ids_by_experiment,
        "artifact_ids_by_experiment": artifact_ids_by_experiment,
        "registry_status": "evaluated_research_only",
        "promotion_eligible": False,
        "deployment_authorized": False,
    }

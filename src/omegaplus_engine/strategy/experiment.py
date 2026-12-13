"""Orchestrate a pre-registered rolling-origin experiment and persist its evidence."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Iterable, Mapping, Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold, evaluate_rolling_origin
from omegaplus_engine.strategy.registry import ExperimentRegistry


def evaluate_registered_experiment(
    registry: ExperimentRegistry, manifest: ExperimentManifest,
    matches: Iterable[MatchRecord], folds: Sequence[EvaluationFold], *,
    benchmark_id_map: Mapping[str, str], evaluated_at_utc: datetime,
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
    if normalized_folds[0].fit_cutoff_utc != manifest.fit_cutoff_utc.astimezone(timezone.utc):
        raise ValueError("first fold fit cutoff must match the frozen manifest cutoff")
    for index, (fold, frozen_cutoff) in enumerate(zip(normalized_folds, manifest.fold_fit_cutoffs_utc)):
        if fold.fit_cutoff_utc != frozen_cutoff.astimezone(timezone.utc):
            raise ValueError(f"fold {index} fit cutoff does not match the pre-registered manifest cutoff")
    for index, (fold, window) in enumerate(zip(normalized_folds, manifest.evaluation_windows)):
        start, end = (value.astimezone(timezone.utc) for value in window)
        if fold.evaluation_start_utc != start or fold.evaluation_end_utc != end:
            raise ValueError(f"fold {index} does not match its pre-registered evaluation window")
        if evaluated_at < end:
            raise ValueError(f"evaluation timestamp precedes fold {index} evaluation end")
    expected_keys = {"league_prevalence"} | ({"champion"} if champion is not None else set())
    if not isinstance(benchmark_id_map, Mapping) or set(benchmark_id_map) != expected_keys:
        raise ValueError("benchmark_id_map must map exactly the active evaluator benchmarks")
    if len(set(benchmark_id_map.values())) != len(manifest.benchmark_ids) or set(benchmark_id_map.values()) != set(manifest.benchmark_ids):
        raise ValueError("benchmark_id_map must cover every pre-registered benchmark exactly once")
    if not {"brier_score", "log_loss"}.issubset(set(manifest.metric_names)):
        raise ValueError("manifest must pre-register both brier_score and log_loss")
    registry.register(manifest)
    if registry.get(manifest.experiment_id)["manifest"] != manifest.to_dict():
        raise ValueError("registered manifest differs from the supplied experiment")
    evidence = evaluate_rolling_origin(
        manifest.candidate, tuple(matches), normalized_folds, champion=champion,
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

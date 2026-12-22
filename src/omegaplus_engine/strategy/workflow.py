"""Pre-register and persist a complete, family-wise evaluated strategy cohort.

Each candidate is evaluated with the same frozen folds and benchmark set.
Every candidate's fold comparisons and full match-level evidence are persisted
through evaluate_registered_experiment before the cohort ranking is returned.
This workflow is research-only and never promotes a candidate.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
from typing import Iterable, Mapping, Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import ExperimentManifest, StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.experiment import evaluate_registered_cohort, evaluate_registered_experiment
from omegaplus_engine.strategy.generator import generate_candidates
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
    evaluated_at_utc: datetime,
    result_available_at_utc_by_match_id: Mapping[str, datetime],
    champion: StrategyCandidate | None = None,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    bootstrap_iterations: int = 2000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
) -> dict:
    """Register the cohort first, persist complete candidate evidence, then rank.

    If a candidate evaluation fails, all cohort manifests remain registered;
    completed candidates retain immutable evidence and unfinished candidates
    remain proposed. Re-run with the same frozen inputs and timestamp to resume.
    """
    cohort = tuple(candidates)
    records = tuple(matches)
    windows = tuple(folds)
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    if not cohort or any(not isinstance(item, StrategyCandidate) for item in cohort):
        raise ValueError("candidates must contain at least one StrategyCandidate")
    if not windows or any(not isinstance(item, EvaluationFold) for item in windows):
        raise ValueError("folds must contain at least one EvaluationFold")
    candidate_ids = [item.candidate_id for item in cohort]
    if len(candidate_ids) != len(set(candidate_ids)):
        raise ValueError("candidate cohort must not contain duplicate candidate IDs")
    market_ids = {item.market_id for item in cohort}
    if len(market_ids) != 1:
        raise ValueError("all candidates in a cohort must use the same market")
    market_id = next(iter(market_ids))
    if champion is not None:
        if not isinstance(champion, StrategyCandidate) or champion.market_id != market_id:
            raise ValueError("champion and candidates must use the same market")
        if champion.candidate_id in candidate_ids:
            raise ValueError("champion must be a distinct candidate from the research cohort")
    if not isinstance(evaluated_at_utc, datetime) or evaluated_at_utc.tzinfo is None:
        raise ValueError("evaluated_at_utc must be timezone-aware")
    if isinstance(confidence_level, bool) or not isinstance(confidence_level, (int, float)) or not 0.5 < confidence_level < 1:
        raise ValueError("confidence_level must be between 0.5 and 1.0")
    benchmark_count = 2 if champion is not None else 1
    comparison_count = len(cohort) * benchmark_count * 2
    adjusted_confidence = 1.0 - (1.0 - float(confidence_level)) / comparison_count
    benchmark_ids = ("league_prevalence",) + ((champion.candidate_id,) if champion else ())
    manifests = tuple(
        ExperimentManifest(
            candidate=item,
            dataset_fingerprint=dataset_fingerprint,
            feature_version=feature_version,
            fit_cutoff_utc=fit_cutoff_utc,
            evaluation_windows=tuple(
                (fold.evaluation_start_utc, fold.evaluation_end_utc) for fold in windows
            ),
            fold_fit_cutoffs_utc=tuple(fold.fit_cutoff_utc for fold in windows),
            benchmark_ids=benchmark_ids,
            metric_names=("brier_score", "log_loss"),
            holdout_id=holdout_id,
            policy_version=policy_version,
        )
        for item in cohort
    )
    for manifest in manifests:
        registry.register(manifest)

    benchmark_map = {"league_prevalence": "league_prevalence"}
    if champion is not None:
        benchmark_map["champion"] = champion.candidate_id
    results = []
    for index, manifest in enumerate(manifests):
        result = evaluate_registered_experiment(
            registry, manifest, records, windows,
            benchmark_id_map=benchmark_map,
            evaluated_at_utc=evaluated_at_utc,
            result_available_at_utc_by_match_id=result_available_at_utc_by_match_id,
            champion=champion,
            minimum_total_samples=minimum_total_samples,
            minimum_samples_per_fold=minimum_samples_per_fold,
            bootstrap_iterations=bootstrap_iterations,
            confidence_level=adjusted_confidence,
            bootstrap_seed=bootstrap_seed + index * 1009,
        )
        results.append(result)

    comparison_key = "champion" if champion is not None else "league_prevalence"
    ranked = sorted(
        results,
        key=lambda item: (
            item["evidence"]["metrics"]["candidate"]["brier_score"],
            item["evidence"]["metrics"]["candidate"]["log_loss"],
            item["evidence"]["candidate_id"],
        ),
    )
    ranking = []
    for rank, item in enumerate(ranked, start=1):
        evidence = item["evidence"]
        paired = evidence["paired_deltas"][comparison_key]
        brier_upper = paired["brier_score_delta_confidence_interval"]["upper"]
        log_upper = paired["log_loss_delta_confidence_interval"]["upper"]
        ranking.append({
            "rank": rank, "candidate_id": evidence["candidate_id"],
            "market_id": evidence["market_id"],
            "brier_score": evidence["metrics"]["candidate"]["brier_score"],
            "log_loss": evidence["metrics"]["candidate"]["log_loss"],
            "comparison_benchmark": comparison_key,
            "familywise_adjusted_confidence_level": adjusted_confidence,
            "comparison_count": comparison_count,
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": brier_upper < 0 and log_upper < 0,
            "research_status": "candidate_research_rank_only",
            "experiment_id": item["experiment_id"],
            "evaluation_artifact_id": item["artifact_id"],
            "evidence_fingerprint": evidence["evidence_fingerprint"],
        })
    cohort_payload = {
        "market_id": market_id, "candidate_ids": candidate_ids,
        "benchmark_ids": list(benchmark_ids),
        "requested_confidence_level": float(confidence_level),
        "familywise_adjusted_confidence_level": adjusted_confidence,
        "comparison_count": comparison_count, "ranking": ranking,
        "experiment_ids": [item["experiment_id"] for item in results],
        "promotion_eligible": False, "deployment_authorized": False,
        "status": "research_cohort_only",
    }
    cohort_payload["evidence_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(cohort_payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return {**cohort_payload, "candidate_results": results, "registry_status": "evaluated"}


def generate_and_evaluate_registered_cohort(
    market_id: str,
    code_version: str,
    matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold],
    registry: ExperimentRegistry,
    *,
    dataset_fingerprint: str,
    feature_version: str,
    fit_cutoff_utc: datetime,
    holdout_id: str,
    policy_version: str,
    evaluated_at_utc: datetime,
    result_available_at_utc_by_match_id: Mapping[str, datetime],
    parent_strategy_id: str | None = None,
    strategy_families: Sequence[str] | None = None,
    parameter_overrides: dict | None = None,
    max_candidates: int = 150,
    champion: StrategyCandidate | None = None,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    bootstrap_iterations: int = 2000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
) -> dict:
    """Generate a deterministic bounded search cohort and evaluate it.

    The search-space fingerprint is returned with the registered experiment
    IDs so the generated cohort can be reproduced. This is research-only:
    no candidate is promoted or deployed by this function.
    """
    candidates = generate_candidates(
        market_id, code_version, parent_strategy_id=parent_strategy_id,
        strategy_families=strategy_families,
        parameter_overrides=parameter_overrides,
        max_candidates=max_candidates,
    )
    search_space = {
        "generator_version": "bounded-strategy-grammar-v1",
        "market_id": market_id,
        "code_version": code_version,
        "parent_strategy_id": parent_strategy_id,
        "strategy_families": sorted(strategy_families) if strategy_families is not None else ["dixon_coles_decay", "poisson_decay"],
        "parameter_overrides": parameter_overrides or {},
        "max_candidates": max_candidates,
        "candidate_ids": [item.candidate_id for item in candidates],
    }
    search_space_fingerprint = "sha256:" + hashlib.sha256(
        json.dumps(search_space, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    normalized_folds = tuple(folds)
    if not normalized_folds:
        raise ValueError("at least one evaluation fold is required")
    if fit_cutoff_utc != normalized_folds[0].fit_cutoff_utc:
        raise ValueError("fit_cutoff_utc must match the first registered fold cutoff")
    benchmark_id_map = {"league_prevalence": "league_prevalence"}
    if champion is not None:
        benchmark_id_map["champion"] = champion.candidate_id
    result = evaluate_registered_cohort(
        registry, candidates, matches, normalized_folds,
        dataset_fingerprint=dataset_fingerprint,
        feature_version=feature_version,
        holdout_id=holdout_id,
        policy_version=policy_version,
        benchmark_id_map=benchmark_id_map,
        evaluated_at_utc=evaluated_at_utc,
        result_available_at_utc_by_match_id=result_available_at_utc_by_match_id,
        champion=champion,
        minimum_total_samples=minimum_total_samples,
        minimum_samples_per_fold=minimum_samples_per_fold,
        bootstrap_iterations=bootstrap_iterations,
        confidence_level=confidence_level,
        bootstrap_seed=bootstrap_seed,
    )
    return {
        **result,
        "generated_candidate_count": len(candidates),
        "search_space": search_space,
        "search_space_fingerprint": search_space_fingerprint,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }

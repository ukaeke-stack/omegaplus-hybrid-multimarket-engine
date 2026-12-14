"""Pre-register and persist a complete, family-wise evaluated strategy cohort.

Each candidate is evaluated with the same frozen folds and benchmark set.
Every candidate's fold comparisons and full match-level evidence are persisted
through evaluate_registered_experiment before the cohort ranking is returned.
This workflow is research-only and never promotes a candidate.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from typing import Iterable, Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import ExperimentManifest, StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.experiment import evaluate_registered_cohort, evaluate_registered_experiment
from omegaplus_engine.strategy.generator import generate_candidates, generate_refined_candidates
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



def generate_refined_candidates_from_registered_cohort(
    registry: ExperimentRegistry,
    parent_candidates: Sequence[StrategyCandidate],
    cohort_result: dict,
    code_version: str,
    *,
    max_candidates: int = 150,
) -> tuple[StrategyCandidate, ...]:
    """Refine only after independently re-reading each ranking claim from the registry.

    The caller's cohort payload is treated as an index, never as evidence.
    Candidate identity, experiment status, artifact ID, fingerprint, market,
    benchmark key and paired confidence-interval bounds are checked against
    immutable registry artifacts before any parent is allowed to seed a child.
    """
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    if not isinstance(cohort_result, dict) or cohort_result.get("status") not in {
        "research_cohort_only", "evaluated"
    }:
        raise ValueError("cohort_result must identify a completed research cohort")
    if cohort_result.get("promotion_eligible") is not False or cohort_result.get("deployment_authorized") is not False:
        raise ValueError("cohort result must remain research-only")
    parents = tuple(parent_candidates)
    if not parents or any(not isinstance(item, StrategyCandidate) for item in parents):
        raise ValueError("parent_candidates must contain StrategyCandidate values")
    market_ids = {item.market_id for item in parents}
    if len(market_ids) != 1 or cohort_result.get("market_id") not in market_ids:
        raise ValueError("parent candidates and registered cohort must share one market")
    ranking = cohort_result.get("ranking")
    if not isinstance(ranking, (list, tuple)) or not ranking:
        raise ValueError("cohort result must include ranking rows")
    experiment_ids = cohort_result.get("experiment_ids")
    if not isinstance(experiment_ids, (list, tuple)) or not experiment_ids:
        raise ValueError("cohort result must include registered experiment IDs")
    stored_by_candidate: dict[str, dict] = {}
    cohort_manifest_signature = None
    for experiment_id in experiment_ids:
        if not isinstance(experiment_id, str) or not experiment_id:
            raise ValueError("cohort experiment IDs must be non-empty strings")
        stored = registry.get(experiment_id)
        candidate_id = stored.get("candidate_id")
        manifest = stored.get("manifest")
        if not isinstance(manifest, dict) or manifest.get("candidate", {}).get("candidate_id") != candidate_id:
            raise ValueError("registered manifest candidate identity is inconsistent")
        signature = {
            key: manifest.get(key)
            for key in (
                "dataset_fingerprint", "feature_version", "fit_cutoff_utc",
                "evaluation_windows", "fold_fit_cutoffs_utc", "benchmark_ids",
                "metric_names", "holdout_id", "policy_version",
            )
        }
        if cohort_manifest_signature is None:
            cohort_manifest_signature = signature
        elif signature != cohort_manifest_signature:
            raise ValueError("registered experiments do not share one frozen cohort manifest")
        if candidate_id in stored_by_candidate:
            raise ValueError("registered cohort contains duplicate candidate experiments")
        if stored.get("market_id") not in market_ids or stored.get("status") != "evaluated":
            raise ValueError("every cohort experiment must be evaluated in the requested market")
        artifact = stored.get("evaluation_artifact")
        if not isinstance(artifact, dict) or not isinstance(artifact.get("evidence"), dict):
            raise ValueError("every cohort experiment must have a persisted evidence artifact")
        evidence = artifact["evidence"]
        fingerprint = evidence.get("evidence_fingerprint")
        if (
            not isinstance(fingerprint, str)
            or artifact.get("evidence_fingerprint") != fingerprint
            or evidence.get("candidate_id") != candidate_id
            or evidence.get("market_id") != stored.get("market_id")
        ):
            raise ValueError("persisted artifact identity or fingerprint metadata is inconsistent")
        fingerprint_payload = {
            key: value for key, value in evidence.items()
            if key not in {"evidence_fingerprint", "status", "promotion_eligible"}
        }
        calculated_fingerprint = "sha256:" + hashlib.sha256(
            json.dumps(
                fingerprint_payload, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
        ).hexdigest()
        if calculated_fingerprint != fingerprint:
            raise ValueError("persisted evidence content does not match its SHA-256 fingerprint")
        calculated_artifact_id = "evaluation_" + hashlib.sha256(
            json.dumps(
                {"experiment_id": experiment_id, "evidence": evidence},
                sort_keys=True, separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()[:24]
        if artifact.get("artifact_id") != calculated_artifact_id:
            raise ValueError("persisted evaluation artifact ID does not match its contents")
        stored_by_candidate[candidate_id] = {
            "experiment_id": experiment_id,
            "artifact_id": artifact.get("artifact_id"),
            "fingerprint": fingerprint,
            "evidence": evidence,
            "manifest": manifest,
        }

    verified_rows = []
    seen = set()
    for row in ranking:
        if not isinstance(row, dict):
            raise ValueError("cohort ranking rows must be mappings")
        candidate_id = row.get("candidate_id")
        if not isinstance(candidate_id, str) or candidate_id in seen:
            raise ValueError("cohort ranking candidate IDs must be unique non-empty strings")
        seen.add(candidate_id)
        stored = stored_by_candidate.get(candidate_id)
        if stored is None:
            raise ValueError("ranking candidate is not present in the registered cohort")
        if row.get("experiment_id") != stored["experiment_id"]:
            raise ValueError("ranking experiment ID does not match registry")
        if row.get("evaluation_artifact_id") != stored["artifact_id"]:
            raise ValueError("ranking artifact ID does not match registry")
        if row.get("evidence_fingerprint") != stored["fingerprint"]:
            raise ValueError("ranking fingerprint does not match registry")
        evidence = stored["evidence"]
        if evidence.get("candidate_id") != candidate_id or evidence.get("market_id") != cohort_result.get("market_id"):
            raise ValueError("ranking candidate does not match the registered evidence market")
        paired = evidence.get("paired_deltas")
        benchmark_key = row.get("comparison_benchmark")
        if not isinstance(paired, dict) or not isinstance(benchmark_key, str) or benchmark_key not in paired:
            raise ValueError("persisted evidence lacks the registered paired benchmark comparison")
        comparison = paired[benchmark_key]
        manifest_benchmarks = stored["manifest"].get("benchmark_ids", [])
        expected_benchmark_id = (
            evidence.get("champion_candidate_id")
            if benchmark_key == "champion"
            else "league_prevalence" if benchmark_key == "league_prevalence" else None
        )
        if expected_benchmark_id is None or expected_benchmark_id not in manifest_benchmarks:
            raise ValueError("ranking benchmark is not part of the pre-registered manifest")
        try:
            brier_upper = comparison["brier_score_delta_confidence_interval"]["upper"]
            log_upper = comparison["log_loss_delta_confidence_interval"]["upper"]
        except (KeyError, TypeError) as exc:
            raise ValueError("persisted paired evidence lacks confidence-interval upper bounds") from exc
        for value in (brier_upper, log_upper):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError("persisted confidence-interval bounds must be numeric")
        robust = brier_upper < 0 and log_upper < 0
        if row.get("beats_benchmark_on_both_metrics_with_adjusted_intervals") is not robust:
            raise ValueError("ranking decision differs from immutable paired evidence")
        verified_rows.append({
            "rank": row.get("rank"),
            "candidate_id": candidate_id,
            "beats_benchmark_on_both_metrics_with_adjusted_intervals": robust,
        })

    if set(stored_by_candidate) != seen:
        raise ValueError("cohort ranking must cover every registered candidate exactly once")
    return generate_refined_candidates(
        parents, verified_rows, code_version, max_candidates=max_candidates
    )




def compute_match_dataset_fingerprint(matches: Iterable[MatchRecord]) -> str:
    """Hash the canonical content of a match dataset, independent of row order."""
    records = tuple(matches)
    if not records or any(not isinstance(item, MatchRecord) for item in records):
        raise ValueError("matches must contain valid MatchRecord values")
    identifiers = [item.match_id for item in records]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("match dataset must not contain duplicate match IDs")
    payload = [
        {
            "match_id": item.match_id,
            "kickoff_utc": item.kickoff_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
            "competition": item.competition,
            "home_team": item.home_team,
            "away_team": item.away_team,
            "home_goals": item.home_goals,
            "away_goals": item.away_goals,
            "source": item.source,
            "retrieved_at_utc": item.retrieved_at_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
        for item in sorted(records, key=lambda value: value.match_id)
    ]
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return "sha256:" + digest


def run_prospective_refinement_validation(
    refined_candidates: Sequence[StrategyCandidate],
    parent_candidate: StrategyCandidate,
    parent_cohort_result: dict,
    parent_registry: ExperimentRegistry,
    matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold],
    registry: ExperimentRegistry,
    *,
    dataset_fingerprint: str,
    feature_version: str,
    holdout_id: str,
    policy_version: str,
    evaluated_at_utc: datetime,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    bootstrap_iterations: int = 2000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
) -> dict:
    """Evaluate refined children against their parent on a strictly later cohort.

    The parent's registered evaluation window is the temporal boundary.
    Children must use a new dataset fingerprint, holdout ID, later fit cutoffs
    and later evaluation windows. Parent evaluation fixtures cannot reappear
    in the prospective input. The parent is the explicit champion benchmark.
    """
    if not isinstance(parent_registry, ExperimentRegistry) or not isinstance(registry, ExperimentRegistry):
        raise ValueError("parent_registry and registry must be ExperimentRegistry instances")
    if not isinstance(parent_candidate, StrategyCandidate):
        raise ValueError("parent_candidate must be a StrategyCandidate")
    children = tuple(refined_candidates)
    if not children or any(not isinstance(item, StrategyCandidate) for item in children):
        raise ValueError("refined_candidates must contain StrategyCandidate values")
    if any(item.market_id != parent_candidate.market_id for item in children):
        raise ValueError("parent and refined candidates must use the same market")
    if any(item.parent_strategy_id != parent_candidate.candidate_id for item in children):
        raise ValueError("every refined candidate must identify the supplied parent")
    if not isinstance(parent_cohort_result, dict) or parent_cohort_result.get("promotion_eligible") is not False:
        raise ValueError("parent cohort must be an explicitly research-only result")
    if parent_cohort_result.get("deployment_authorized") is not False:
        raise ValueError("parent cohort must not authorize deployment")
    parent_experiment_ids = parent_cohort_result.get("experiment_ids")
    if not isinstance(parent_experiment_ids, (list, tuple)) or not parent_experiment_ids:
        raise ValueError("parent cohort must identify its registered experiments")

    parent_manifests = []
    parent_evaluation_ids = set()
    for experiment_id in parent_experiment_ids:
        stored = parent_registry.get(experiment_id)
        manifest = stored.get("manifest")
        artifact = stored.get("evaluation_artifact")
        if (
            stored.get("candidate_id") != parent_candidate.candidate_id
            or stored.get("market_id") != parent_candidate.market_id
            or stored.get("status") != "evaluated"
            or not isinstance(manifest, dict)
            or not isinstance(artifact, dict)
            or not isinstance(artifact.get("evidence"), dict)
        ):
            continue
        evidence = artifact["evidence"]
        fingerprint = evidence.get("evidence_fingerprint")
        fingerprint_payload = {
            key: value for key, value in evidence.items()
            if key not in {"evidence_fingerprint", "status", "promotion_eligible"}
        }
        calculated_fingerprint = "sha256:" + hashlib.sha256(
            json.dumps(
                fingerprint_payload, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
        ).hexdigest()
        calculated_artifact_id = "evaluation_" + hashlib.sha256(
            json.dumps(
                {"experiment_id": experiment_id, "evidence": evidence},
                sort_keys=True, separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
        ).hexdigest()[:24]
        if (
            evidence.get("candidate_id") != parent_candidate.candidate_id
            or evidence.get("market_id") != parent_candidate.market_id
            or not isinstance(fingerprint, str)
            or artifact.get("evidence_fingerprint") != fingerprint
            or fingerprint != calculated_fingerprint
            or artifact.get("artifact_id") != calculated_artifact_id
        ):
            raise ValueError("parent evaluation artifact failed immutable evidence integrity checks")
        parent_manifests.append(manifest)
        ids = evidence.get("evaluation_fixture_ids", [])
        if not isinstance(ids, list):
            raise ValueError("parent evaluation fixture IDs are malformed")
        parent_evaluation_ids.update(ids)
    if not parent_manifests:
        raise ValueError("parent candidate has no evaluated registered experiment in the supplied cohort")
    parent_windows = [
        window
        for manifest in parent_manifests
        for window in manifest.get("evaluation_windows", [])
    ]
    if not parent_windows:
        raise ValueError("parent manifest has no registered evaluation windows")
    previous_end = max(
        datetime.fromisoformat(item["end_utc"].replace("Z", "+00:00"))
        for item in parent_windows
    )
    parent_dataset_fingerprints = {item.get("dataset_fingerprint") for item in parent_manifests}
    parent_holdout_ids = {item.get("holdout_id") for item in parent_manifests}
    if dataset_fingerprint in parent_dataset_fingerprints:
        raise ValueError("prospective validation requires a new dataset fingerprint")
    if holdout_id in parent_holdout_ids:
        raise ValueError("prospective validation requires a new holdout ID")

    records = tuple(matches)
    if not records or any(not isinstance(item, MatchRecord) for item in records):
        raise ValueError("prospective validation requires valid new match records")
    new_match_ids = [item.match_id for item in records]
    if len(new_match_ids) != len(set(new_match_ids)):
        raise ValueError("prospective match IDs must be unique")
    if parent_evaluation_ids.intersection(new_match_ids):
        raise ValueError("prospective validation cannot reuse parent evaluation fixtures")
    if any(item.kickoff_utc <= previous_end for item in records):
        raise ValueError("prospective validation match records must be later than the parent evaluation window")
    if dataset_fingerprint != compute_match_dataset_fingerprint(records):
        raise ValueError("dataset_fingerprint does not match canonical prospective match records")

    windows = tuple(folds)
    if not windows or any(not isinstance(item, EvaluationFold) for item in windows):
        raise ValueError("prospective validation requires valid evaluation folds")
    if any(item.fit_cutoff_utc < previous_end for item in windows):
        raise ValueError("prospective fit cutoffs must not precede the parent evaluation boundary")
    if any(item.evaluation_start_utc < previous_end for item in windows):
        raise ValueError("prospective evaluation windows must start after the parent evaluation boundary")
    if any(left.evaluation_end_utc > right.evaluation_start_utc for left, right in zip(windows, windows[1:])):
        raise ValueError("prospective evaluation folds must be chronological and non-overlapping")

    result = run_registered_candidate_cohort(
        children, records, windows, registry,
        dataset_fingerprint=dataset_fingerprint,
        feature_version=feature_version,
        fit_cutoff_utc=windows[0].fit_cutoff_utc,
        holdout_id=holdout_id,
        policy_version=policy_version,
        evaluated_at_utc=evaluated_at_utc,
        champion=parent_candidate,
        minimum_total_samples=minimum_total_samples,
        minimum_samples_per_fold=minimum_samples_per_fold,
        bootstrap_iterations=bootstrap_iterations,
        confidence_level=confidence_level,
        bootstrap_seed=bootstrap_seed,
    )
    result["validation_mode"] = "prospective_parent_comparison"
    result["parent_candidate_id"] = parent_candidate.candidate_id
    result["parent_evaluation_boundary_utc"] = previous_end.isoformat().replace("+00:00", "Z")
    result["promotion_eligible"] = False
    result["deployment_authorized"] = False
    return result

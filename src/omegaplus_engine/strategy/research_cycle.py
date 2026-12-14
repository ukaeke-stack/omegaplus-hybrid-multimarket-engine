"""Bounded, evidence-gated orchestration for repeatable strategy research cycles.

The controller automates candidate evaluation and evidence-verified refinement.
It deliberately stops before prospective shadow promotion or deployment.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
import threading
from typing import Callable, Iterable, Sequence, TypeVar

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal
from omegaplus_engine.strategy.workflow import (
    generate_refined_candidates_from_registered_cohort,
    run_registered_candidate_cohort,
)


_T = TypeVar("_T")


def _run_with_cycle_heartbeat(
    journal: ResearchCycleJournal,
    cycle_id: str,
    worker_id: str,
    lease_seconds: int,
    operation: Callable[[], _T],
) -> _T:
    """Keep the durable lease alive during a potentially long evaluation."""
    stop = threading.Event()
    failures: list[BaseException] = []
    interval = max(0.1, lease_seconds / 3)

    def heartbeat() -> None:
        while not stop.wait(interval):
            try:
                journal.renew_lease(
                    cycle_id, worker_id, now_utc=datetime.now(timezone.utc),
                    lease_seconds=lease_seconds,
                )
            except BaseException as exc:
                failures.append(exc)
                stop.set()
                return

    thread = threading.Thread(target=heartbeat, name="research-cycle-heartbeat", daemon=True)
    thread.start()
    try:
        result = operation()
    finally:
        stop.set()
        thread.join()
    if failures:
        raise RuntimeError("research cycle lease heartbeat failed; evaluation result rejected") from failures[0]
    return result



def _restore_checkpoint_candidates(
    checkpoint: dict,
    *,
    expected_round: int,
    expected_candidate_ids: Sequence[str],
    max_rounds: int,
) -> tuple[tuple[StrategyCandidate, ...] | None, str | None]:
    """Validate checkpoint meaning, not only its journal checksum, before resume."""
    if not isinstance(checkpoint, dict):
        raise ValueError("research cycle checkpoint must be a mapping")
    result = checkpoint.get("round_result")
    if (not isinstance(result, dict) or isinstance(result.get("round"), bool)
            or result.get("round") != expected_round):
        raise ValueError("research cycle checkpoint round identity is inconsistent")
    candidate_ids = result.get("candidate_ids")
    if candidate_ids != list(expected_candidate_ids):
        raise ValueError("research cycle checkpoint candidate lineage is inconsistent")
    experiment_ids = result.get("experiment_ids")
    if (
        not isinstance(experiment_ids, list) or not experiment_ids
        or any(not isinstance(item, str) or not item.strip() for item in experiment_ids)
    ):
        raise ValueError("research cycle checkpoint experiment identities are invalid")
    fingerprint = result.get("evidence_fingerprint")
    if (
        not isinstance(fingerprint, str) or not fingerprint.startswith("sha256:")
        or len(fingerprint) != 71
        or any(char not in "0123456789abcdef" for char in fingerprint[7:])
    ):
        raise ValueError("research cycle checkpoint evidence fingerprint is invalid")
    ranking = result.get("ranking")
    if not isinstance(ranking, list) or len(ranking) != len(experiment_ids):
        raise ValueError("research cycle checkpoint ranking must cover every experiment")
    if len(set(experiment_ids)) != len(experiment_ids):
        raise ValueError("research cycle checkpoint experiment identities must be unique")
    expected_candidates = set(expected_candidate_ids)
    seen_candidates = set()
    seen_experiments = set()
    ranking_order = []
    cohort_market = None
    cohort_comparison_count = None
    cohort_confidence = None
    for expected_rank, row in enumerate(ranking, start=1):
        if (not isinstance(row, dict) or isinstance(row.get("rank"), bool)
                or row.get("rank") != expected_rank):
            raise ValueError("research cycle checkpoint ranking order is invalid")
        candidate_id = row.get("candidate_id")
        experiment_id = row.get("experiment_id")
        row_fingerprint = row.get("evidence_fingerprint")
        if (not isinstance(candidate_id, str) or not candidate_id.strip()
                or candidate_id not in expected_candidates or candidate_id in seen_candidates):
            raise ValueError("research cycle checkpoint ranking candidate identities are invalid")
        if not isinstance(experiment_id, str) or experiment_id not in experiment_ids or experiment_id in seen_experiments:
            raise ValueError("research cycle checkpoint ranking experiment identity is invalid")
        if (
            not isinstance(row_fingerprint, str) or not row_fingerprint.startswith("sha256:")
            or len(row_fingerprint) != 71
            or any(char not in "0123456789abcdef" for char in row_fingerprint[7:])
        ):
            raise ValueError("research cycle checkpoint ranking evidence fingerprint is invalid")
        market_id = row.get("market_id")
        if not isinstance(market_id, str) or not market_id.strip():
            raise ValueError("research cycle checkpoint ranking market identity is invalid")
        if cohort_market is None:
            cohort_market = market_id
        elif market_id != cohort_market:
            raise ValueError("research cycle checkpoint ranking mixes market identities")
        metric_values = []
        for metric in ("brier_score", "log_loss"):
            value = row.get(metric)
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(value) or value < 0
                    or (metric == "brier_score" and value > 1)):
                raise ValueError("research cycle checkpoint ranking metrics must be finite and in range")
            metric_values.append(float(value))
        ranking_order.append((*metric_values, candidate_id))
        comparison_count = row.get("comparison_count")
        adjusted_confidence = row.get("familywise_adjusted_confidence_level")
        if isinstance(comparison_count, bool) or not isinstance(comparison_count, int) or comparison_count < 1:
            raise ValueError("research cycle checkpoint ranking comparison count is invalid")
        if (
            isinstance(adjusted_confidence, bool)
            or not isinstance(adjusted_confidence, (int, float))
            or not math.isfinite(adjusted_confidence)
            or not 0.5 < adjusted_confidence < 1
        ):
            raise ValueError("research cycle checkpoint ranking confidence level is invalid")
        if cohort_comparison_count is None:
            cohort_comparison_count = comparison_count
            cohort_confidence = float(adjusted_confidence)
        elif comparison_count != cohort_comparison_count or float(adjusted_confidence) != cohort_confidence:
            raise ValueError("research cycle checkpoint ranking uses inconsistent cohort statistics")
        if not isinstance(row.get("comparison_benchmark"), str) or not row["comparison_benchmark"]:
            raise ValueError("research cycle checkpoint ranking benchmark is invalid")
        if not isinstance(row.get("beats_benchmark_on_both_metrics_with_adjusted_intervals"), bool):
            raise ValueError("research cycle checkpoint ranking decision is invalid")
        if row.get("research_status") != "candidate_research_rank_only":
            raise ValueError("research cycle checkpoint ranking status is invalid")
        if not isinstance(row.get("evaluation_artifact_id"), str) or not row["evaluation_artifact_id"]:
            raise ValueError("research cycle checkpoint ranking artifact identity is invalid")
        seen_candidates.add(candidate_id)
        seen_experiments.add(experiment_id)
    if seen_experiments != set(experiment_ids):
        raise ValueError("research cycle checkpoint ranking does not cover its experiments")
    if seen_candidates != expected_candidates:
        raise ValueError("research cycle checkpoint ranking does not cover its candidates")
    if ranking_order != sorted(ranking_order):
        raise ValueError("research cycle checkpoint ranking order differs from its metric ordering")

    stop_reason = checkpoint.get("stop_reason")
    next_specs = checkpoint.get("next_candidates")
    if stop_reason is not None and stop_reason != "no_evidence_qualified_refinements":
        raise ValueError("research cycle checkpoint stop reason is not recognized")
    if stop_reason is not None or expected_round == max_rounds:
        if next_specs is not None:
            raise ValueError("terminal research cycle checkpoint cannot contain next candidates")
        return None, stop_reason
    if not isinstance(next_specs, list) or not next_specs:
        raise ValueError("non-terminal research cycle checkpoint must contain next candidates")

    restored = []
    parent_ids = set(expected_candidate_ids)
    for spec in next_specs:
        if not isinstance(spec, dict):
            raise ValueError("research cycle checkpoint candidate must be a mapping")
        try:
            candidate = StrategyCandidate(
                spec["market_id"], spec["strategy_family"], spec["parameters"],
                spec["code_version"], spec["hypothesis"], spec.get("parent_strategy_id"),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("research cycle checkpoint candidate is invalid") from exc
        if spec.get("candidate_id") != candidate.candidate_id:
            raise ValueError("research cycle checkpoint candidate identity does not match its manifest")
        if candidate.parent_strategy_id not in parent_ids:
            raise ValueError("research cycle checkpoint candidate has an unknown parent")
        restored.append(candidate)
    if len({item.candidate_id for item in restored}) != len(restored):
        raise ValueError("research cycle checkpoint contains duplicate next candidates")
    return tuple(restored), None


def _verify_checkpoint_refinement(
    registry: ExperimentRegistry,
    parent_candidates: Sequence[StrategyCandidate],
    checkpoint: dict,
    restored_candidates: Sequence[StrategyCandidate],
    *,
    cycle_fingerprint: str,
    round_index: int,
    max_candidates: int,
) -> None:
    """Re-derive resumed candidates from immutable registry evidence."""
    round_result = checkpoint["round_result"]
    ranking = round_result["ranking"]
    cohort_result = {
        "status": "research_cohort_only",
        "market_id": ranking[0]["market_id"],
        "experiment_ids": round_result["experiment_ids"],
        "ranking": ranking,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }
    verified = generate_refined_candidates_from_registered_cohort(
        registry,
        parent_candidates,
        cohort_result,
        code_version=f"research-cycle:{cycle_fingerprint}:round-{round_index + 1}",
        max_candidates=max_candidates,
    )
    if tuple(item.to_dict() for item in verified) != tuple(
        item.to_dict() for item in restored_candidates
    ):
        raise ValueError(
            "research cycle checkpoint next candidates differ from registry-verified refinement"
        )


def run_bounded_research_cycle(
    registry: ExperimentRegistry,
    seed_candidates: Sequence[StrategyCandidate],
    matches: Iterable[MatchRecord],
    folds: Sequence[EvaluationFold],
    *,
    dataset_fingerprint: str,
    feature_version: str,
    fit_cutoff_utc: datetime,
    holdout_id: str,
    policy_version: str,
    evaluated_at_utc: datetime,
    max_rounds: int = 2,
    max_candidates_per_round: int = 150,
    champion: StrategyCandidate | None = None,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    bootstrap_iterations: int = 2000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
    journal: ResearchCycleJournal | None = None,
    worker_id: str | None = None,
    lease_seconds: int = 3600,
) -> dict:
    """Evaluate a bounded cohort, verify its stored evidence, and refine iteratively.

    All rounds reuse the same frozen dataset, folds, benchmarks and evaluation
    timestamp. The ExperimentRegistry remains the durable record: repeating a
    cycle with identical inputs is safe only when those frozen inputs are kept
    identical. Every returned round is research-only; this function cannot
    promote, activate, rollback or deploy a strategy.
    """
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    candidates = tuple(seed_candidates)
    if not candidates or any(not isinstance(item, StrategyCandidate) for item in candidates):
        raise ValueError("seed_candidates must contain StrategyCandidate values")
    if len({item.candidate_id for item in candidates}) != len(candidates):
        raise ValueError("seed_candidates must have unique candidate identities")
    normalized_folds = tuple(folds)
    if not normalized_folds or any(not isinstance(item, EvaluationFold) for item in normalized_folds):
        raise ValueError("folds must contain at least one EvaluationFold")
    if not isinstance(evaluated_at_utc, datetime) or evaluated_at_utc.tzinfo is None or evaluated_at_utc.utcoffset() is None:
        raise ValueError("evaluated_at_utc must be timezone-aware")
    if not isinstance(fit_cutoff_utc, datetime) or fit_cutoff_utc.tzinfo is None or fit_cutoff_utc.utcoffset() is None:
        raise ValueError("fit_cutoff_utc must be timezone-aware")
    if fit_cutoff_utc.astimezone(timezone.utc) != normalized_folds[0].fit_cutoff_utc:
        raise ValueError("fit_cutoff_utc must match the first fold's frozen fit cutoff")
    for name, value in (
        ("dataset_fingerprint", dataset_fingerprint),
        ("feature_version", feature_version),
        ("holdout_id", holdout_id),
        ("policy_version", policy_version),
    ):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{name} must be non-empty")
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int) or not 1 <= max_rounds <= 5:
        raise ValueError("max_rounds must be an integer from 1 to 5")
    if (
        isinstance(max_candidates_per_round, bool)
        or not isinstance(max_candidates_per_round, int)
        or not 1 <= max_candidates_per_round <= 150
    ):
        raise ValueError("max_candidates_per_round must be an integer from 1 to 150")

    records = tuple(matches)
    if any(not isinstance(item, MatchRecord) for item in records):
        raise ValueError("matches must contain canonical MatchRecord values")
    evaluated_at = evaluated_at_utc.astimezone(timezone.utc)
    cycle_inputs = {
        "controller_version": "bounded-evidence-cycle-v1",
        "seed_candidate_ids": [item.candidate_id for item in candidates],
        "dataset_fingerprint": dataset_fingerprint,
        "feature_version": feature_version,
        "fit_cutoff_utc": fit_cutoff_utc.astimezone(timezone.utc).isoformat(),
        "folds": [
            {
                "fit_cutoff_utc": fold.fit_cutoff_utc.isoformat(),
                "start_utc": fold.evaluation_start_utc.isoformat(),
                "end_utc": fold.evaluation_end_utc.isoformat(),
            }
            for fold in normalized_folds
        ],
        "holdout_id": holdout_id,
        "policy_version": policy_version,
        "evaluated_at_utc": evaluated_at.isoformat(),
        "champion_candidate_id": champion.candidate_id if champion else None,
        "max_rounds": max_rounds,
        "max_candidates_per_round": max_candidates_per_round,
        "minimum_total_samples": minimum_total_samples,
        "minimum_samples_per_fold": minimum_samples_per_fold,
        "bootstrap_iterations": bootstrap_iterations,
        "confidence_level": confidence_level,
        "bootstrap_seed": bootstrap_seed,
    }
    cycle_fingerprint = "sha256:" + hashlib.sha256(
        json.dumps(cycle_inputs, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()

    rounds: list[dict] = []
    current = candidates
    stop_reason = "maximum_rounds_reached"
    completed_rounds = 0
    if journal is not None:
        if not isinstance(journal, ResearchCycleJournal):
            raise ValueError("journal must be a ResearchCycleJournal")
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id is required when a durable journal is supplied")
        stored_cycle = journal.create_or_get_cycle(
            cycle_fingerprint, cycle_inputs, now_utc=datetime.now(timezone.utc)
        )
        saved = journal.list_rounds(cycle_fingerprint)
        if len(saved) > max_rounds:
            raise ValueError("journal contains more completed rounds than this cycle permits")
        for expected_round, record in enumerate(saved, start=1):
            if record.get("round_index") != expected_round:
                raise ValueError("journal research cycle rounds are not sequential")
            checkpoint = record["checkpoint"]
            restored, checkpoint_stop = _restore_checkpoint_candidates(
                checkpoint,
                expected_round=expected_round,
                expected_candidate_ids=[item.candidate_id for item in current],
                max_rounds=max_rounds,
            )
            if restored is not None:
                _verify_checkpoint_refinement(
                    registry,
                    current,
                    checkpoint,
                    restored,
                    cycle_fingerprint=cycle_fingerprint,
                    round_index=expected_round,
                    max_candidates=max_candidates_per_round,
                )
            rounds.append(checkpoint["round_result"])
            completed_rounds += 1
            if checkpoint_stop:
                stop_reason = checkpoint_stop
            if restored is not None:
                current = restored
        if stored_cycle["status"] in ("completed", "stopped"):
            if completed_rounds == 0:
                raise ValueError("terminal research cycle has no verified round checkpoints")
            terminal_reason = stored_cycle.get("stop_reason") or "maximum_rounds_reached"
            if terminal_reason != stop_reason and not (
                terminal_reason == "maximum_rounds_reached" and completed_rounds == max_rounds
            ):
                raise ValueError("terminal research cycle stop reason differs from its checkpoints")
            return {
                "research_cycle_fingerprint": cycle_fingerprint,
                "controller_version": cycle_inputs["controller_version"],
                "rounds_completed": len(rounds), "rounds": rounds,
                "stop_reason": terminal_reason, "promotion_eligible": False,
                "deployment_authorized": False, "production_model_changed": False,
                "resumed_from_round": len(rounds),
            }
        journal.acquire_lease(
            cycle_fingerprint, worker_id, now_utc=datetime.now(timezone.utc),
            lease_seconds=lease_seconds,
        )
        if saved and saved[-1]["checkpoint"].get("stop_reason"):
            journal.finish(
                cycle_fingerprint, owner_id=worker_id, status="stopped",
                stop_reason=stop_reason, now_utc=datetime.now(timezone.utc),
            )
            return {
                "research_cycle_fingerprint": cycle_fingerprint,
                "controller_version": cycle_inputs["controller_version"],
                "rounds_completed": len(rounds), "rounds": rounds,
                "stop_reason": stop_reason, "promotion_eligible": False,
                "deployment_authorized": False, "production_model_changed": False,
                "resumed_from_round": completed_rounds,
            }

    for round_index in range(completed_rounds, max_rounds):
        evaluate_cohort = lambda: run_registered_candidate_cohort(
            current,
            records,
            normalized_folds,
            registry,
            dataset_fingerprint=dataset_fingerprint,
            feature_version=feature_version,
            fit_cutoff_utc=fit_cutoff_utc,
            holdout_id=holdout_id,
            policy_version=policy_version,
            evaluated_at_utc=evaluated_at,
            champion=champion,
            minimum_total_samples=minimum_total_samples,
            minimum_samples_per_fold=minimum_samples_per_fold,
            bootstrap_iterations=bootstrap_iterations,
            confidence_level=confidence_level,
            bootstrap_seed=bootstrap_seed + round_index * 100_003,
        )
        cohort = (
            _run_with_cycle_heartbeat(journal, cycle_fingerprint, worker_id, lease_seconds, evaluate_cohort)
            if journal is not None else evaluate_cohort()
        )
        if cohort.get("promotion_eligible") is not False or cohort.get("deployment_authorized") is not False:
            raise ValueError("candidate cohort violated the research-only authorization boundary")
        round_result = {
            "round": round_index + 1,
            "candidate_ids": [item.candidate_id for item in current],
            "experiment_ids": list(cohort.get("experiment_ids", ())),
            "evidence_fingerprint": cohort.get("evidence_fingerprint"),
            "ranking": cohort.get("ranking", []),
            "cohort": cohort,
        }
        next_candidates = None
        round_stop_reason = None
        if round_index + 1 < max_rounds:
            refined = generate_refined_candidates_from_registered_cohort(
                registry,
                current,
                cohort,
                code_version=f"research-cycle:{cycle_fingerprint}:round-{round_index + 2}",
                max_candidates=max_candidates_per_round,
            )
            if not refined:
                stop_reason = "no_evidence_qualified_refinements"
                round_stop_reason = stop_reason
            else:
                parent_ids = {item.candidate_id for item in current}
                if any(item.parent_strategy_id not in parent_ids for item in refined):
                    raise ValueError("refined candidate does not identify a parent from the evaluated cohort")
                if len({item.candidate_id for item in refined}) != len(refined):
                    raise ValueError("refinement returned duplicate candidate identities")
                current = tuple(refined)
                next_candidates = current
        rounds.append(round_result)
        if journal is not None:
            checkpoint = {
                "round_result": {
                    key: value for key, value in round_result.items() if key != "cohort"
                },
                "next_candidates": [item.to_dict() for item in next_candidates] if next_candidates else None,
                "stop_reason": round_stop_reason,
            }
            journal.append_round(
                cycle_fingerprint, round_index + 1, checkpoint,
                owner_id=worker_id, now_utc=datetime.now(timezone.utc),
            )
        if round_stop_reason:
            break

    if journal is not None:
        terminal = "stopped" if stop_reason == "no_evidence_qualified_refinements" else "completed"
        journal.finish(
            cycle_fingerprint, owner_id=worker_id, status=terminal,
            stop_reason=stop_reason, now_utc=datetime.now(timezone.utc),
        )

    return {
        "research_cycle_fingerprint": cycle_fingerprint,
        "controller_version": cycle_inputs["controller_version"],
        "rounds_completed": len(rounds),
        "rounds": rounds,
        "resumed_from_round": completed_rounds,
        "stop_reason": stop_reason,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
    }

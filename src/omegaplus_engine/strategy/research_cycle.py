"""Bounded, evidence-gated orchestration for repeatable strategy research cycles.

The controller automates candidate evaluation and evidence-verified refinement.
It deliberately stops before prospective shadow promotion or deployment.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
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
    operation: Callable[[Callable[[], None]], _T],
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

    def ensure_lease_healthy() -> None:
        if failures:
            raise RuntimeError(
                "research cycle lease heartbeat failed; checkpoint path rejected"
            ) from failures[0]

    thread = threading.Thread(target=heartbeat, name="research-cycle-heartbeat", daemon=True)
    thread.start()
    try:
        result = operation(ensure_lease_healthy)
    finally:
        stop.set()
        thread.join()
    if failures:
        raise RuntimeError("research cycle lease heartbeat failed; evaluation result rejected") from failures[0]
    return result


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
        if stored_cycle["status"] in ("completed", "stopped"):
            rounds.extend(record["checkpoint"]["round_result"] for record in saved)
            terminal_reason = stored_cycle.get("stop_reason") or "maximum_rounds_reached"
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
        if len(saved) > max_rounds:
            raise ValueError("journal contains more completed rounds than this cycle permits")
        for record in saved:
            checkpoint = record["checkpoint"]
            rounds.append(checkpoint["round_result"])
            completed_rounds += 1
            if checkpoint.get("stop_reason"):
                stop_reason = checkpoint["stop_reason"]
            next_specs = checkpoint.get("next_candidates")
            if next_specs is not None:
                current = tuple(
                    StrategyCandidate(
                        item["market_id"], item["strategy_family"], item["parameters"],
                        item["code_version"], item["hypothesis"], item.get("parent_strategy_id"),
                    )
                    for item in next_specs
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
        def execute_complete_round(ensure_lease_healthy=lambda: None):
            cohort = run_registered_candidate_cohort(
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
                    round_stop_reason = "no_evidence_qualified_refinements"
                else:
                    parent_ids = {item.candidate_id for item in current}
                    if any(item.parent_strategy_id not in parent_ids for item in refined):
                        raise ValueError("refined candidate does not identify a parent from the evaluated cohort")
                    if len({item.candidate_id for item in refined}) != len(refined):
                        raise ValueError("refinement returned duplicate candidate identities")
                    next_candidates = tuple(refined)
            if journal is not None:
                # A renewal may fail while refinement is running. Recheck the
                # heartbeat immediately before the durable checkpoint write.
                ensure_lease_healthy()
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
            return round_result, next_candidates, round_stop_reason

        # Keep ownership alive across evaluation, evidence-based refinement and
        # the lease-checked durable checkpoint write, not just model evaluation.
        if journal is not None:
            round_result, next_candidates, round_stop_reason = _run_with_cycle_heartbeat(
                journal, cycle_fingerprint, worker_id, lease_seconds, execute_complete_round,
            )
        else:
            round_result, next_candidates, round_stop_reason = execute_complete_round()
        rounds.append(round_result)
        if next_candidates is not None:
            current = next_candidates
        if round_stop_reason:
            stop_reason = round_stop_reason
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

"""Research-cycle orchestration using distinct chronological datasets per round.

A child candidate is generated from a verified parent cohort, then evaluated
only on a later, non-overlapping fixture set. This module is research-only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import threading
from typing import Callable, Iterable, Mapping, Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.registry import ExperimentRegistry
from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal
from omegaplus_engine.strategy.workflow import (
    generate_refined_candidates_from_registered_cohort,
    run_registered_candidate_cohort,
)


def _run_with_lease_heartbeat(
    operation: Callable[[Callable[[], None]], object],
    journal: ResearchCycleJournal | None,
    cycle_id: str,
    worker_id: str | None,
    lease_seconds: int,
) -> object:
    """Keep a durable cycle lease alive during a potentially long research operation."""
    if journal is None:
        return operation(lambda: None)
    if not isinstance(worker_id, str) or not worker_id.strip():
        raise ValueError("worker_id is required for lease heartbeats")
    interval = max(0.1, lease_seconds / 3)
    stopped = threading.Event()
    heartbeat_errors: list[Exception] = []

    def heartbeat() -> None:
        while not stopped.wait(interval):
            try:
                journal.renew_lease(
                    cycle_id, worker_id, now_utc=datetime.now(timezone.utc),
                    lease_seconds=lease_seconds,
                )
            except Exception as exc:
                heartbeat_errors.append(exc)
                stopped.set()
                return

    thread = threading.Thread(
        target=heartbeat, name="omegaplus-research-cycle-lease", daemon=True
    )
    def ensure_lease() -> None:
        if heartbeat_errors:
            raise RuntimeError("research-cycle lease heartbeat failed") from heartbeat_errors[0]

    thread.start()
    try:
        result = operation(ensure_lease)
    finally:
        stopped.set()
        thread.join()
    if heartbeat_errors:
        raise RuntimeError("research-cycle lease heartbeat failed") from heartbeat_errors[0]
    return result


@dataclass(frozen=True)
class ResearchRoundDataset:
    """One immutable chronological evidence partition for one research round."""

    matches: tuple[MatchRecord, ...]
    folds: tuple[EvaluationFold, ...]
    dataset_fingerprint: str
    feature_version: str
    fit_cutoff_utc: datetime
    holdout_id: str
    policy_version: str
    evaluated_at_utc: datetime


def _utc(value: datetime, name: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _canonical_dataset_fingerprint(matches: Sequence[MatchRecord]) -> str:
    if not matches or any(not isinstance(item, MatchRecord) for item in matches):
        raise ValueError("each round must contain canonical MatchRecord values")
    ids = [item.match_id for item in matches]
    if len(ids) != len(set(ids)):
        raise ValueError("round dataset contains duplicate fixture IDs")
    payload = [
        {
            "match_id": item.match_id,
            "kickoff_utc": _utc(item.kickoff_utc, "kickoff_utc").isoformat(),
            "competition": item.competition,
            "home_team": item.home_team,
            "away_team": item.away_team,
            "home_goals": item.home_goals,
            "away_goals": item.away_goals,
        }
        for item in sorted(matches, key=lambda item: item.match_id)
    ]
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    return "sha256:" + digest


def _validate_rounds(rounds: Sequence[ResearchRoundDataset]) -> tuple[set[str], datetime]:
    if not rounds:
        raise ValueError("at least one independent research round dataset is required")
    all_fixture_ids: set[str] = set()
    previous_window_end: datetime | None = None
    previous_fit_cutoff: datetime | None = None
    for index, item in enumerate(rounds):
        if not isinstance(item, ResearchRoundDataset):
            raise ValueError("round_datasets must contain ResearchRoundDataset values")
        matches = tuple(item.matches)
        folds = tuple(item.folds)
        if not folds or any(not isinstance(fold, EvaluationFold) for fold in folds):
            raise ValueError("every round requires valid chronological evaluation folds")
        actual_fingerprint = _canonical_dataset_fingerprint(matches)
        if item.dataset_fingerprint != actual_fingerprint:
            raise ValueError(f"round {index + 1} dataset fingerprint does not match fixture content")
        fit_cutoff = _utc(item.fit_cutoff_utc, "fit_cutoff_utc")
        evaluated_at = _utc(item.evaluated_at_utc, "evaluated_at_utc")
        if fit_cutoff != _utc(folds[0].fit_cutoff_utc, "fold fit cutoff"):
            raise ValueError("round fit cutoff must match the first fold's fit cutoff")
        window_start = min(_utc(fold.evaluation_start_utc, "evaluation_start_utc") for fold in folds)
        window_end = max(_utc(fold.evaluation_end_utc, "evaluation_end_utc") for fold in folds)
        if previous_window_end is not None and window_start <= previous_window_end:
            raise ValueError("successive research rounds must use strictly later, non-overlapping evaluation windows")
        if previous_fit_cutoff is not None and fit_cutoff <= previous_fit_cutoff:
            raise ValueError("successive research rounds require strictly later fit cutoffs")
        if evaluated_at < window_end:
            raise ValueError("round evaluation timestamp cannot precede its evaluation window")
        if not item.feature_version or not item.holdout_id or not item.policy_version:
            raise ValueError("round feature, holdout and policy identifiers must be non-empty")
        fixture_ids = {match.match_id for match in matches}
        if all_fixture_ids.intersection(fixture_ids):
            raise ValueError("fixture IDs must never be reused across research rounds")
        all_fixture_ids.update(fixture_ids)
        previous_window_end = window_end
        previous_fit_cutoff = fit_cutoff
    fingerprints = [item.dataset_fingerprint for item in rounds]
    holdouts = [item.holdout_id for item in rounds]
    if len(fingerprints) != len(set(fingerprints)) or len(holdouts) != len(set(holdouts)):
        raise ValueError("each round requires a distinct dataset fingerprint and holdout ID")
    return all_fixture_ids, previous_window_end  # type: ignore[return-value]


def run_independent_research_cycles(
    registry: ExperimentRegistry,
    seed_candidates: Sequence[StrategyCandidate],
    round_datasets: Sequence[ResearchRoundDataset],
    *,
    champion: StrategyCandidate | None = None,
    max_candidates_per_round: int = 150,
    minimum_total_samples: int = 1,
    minimum_samples_per_fold: int = 1,
    bootstrap_iterations: int = 2000,
    confidence_level: float = 0.95,
    bootstrap_seed: int = 1729,
    journal: ResearchCycleJournal | None = None,
    worker_id: str | None = None,
    lease_seconds: int = 3600,
    cycle_scope: Mapping[str, str] | None = None,
) -> dict:
    """Evaluate, refine from verified evidence, then test children on later data.

    Each round gets its own frozen dataset, folds, holdout and evaluation time.
    The cycle stops if no evidence-qualified refinement exists. It cannot
    promote, activate, rollback or deploy any strategy.
    """
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    candidates = tuple(seed_candidates)
    if not candidates or any(not isinstance(item, StrategyCandidate) for item in candidates):
        raise ValueError("seed_candidates must contain StrategyCandidate values")
    if len({item.candidate_id for item in candidates}) != len(candidates):
        raise ValueError("seed candidate IDs must be unique")
    if not 1 <= max_candidates_per_round <= 150:
        raise ValueError("max_candidates_per_round must be between 1 and 150")
    _validate_rounds(tuple(round_datasets))
    if cycle_scope is not None:
        if not isinstance(cycle_scope, Mapping):
            raise ValueError("cycle_scope must be a mapping")
        required_scope = {"hypothesis_id", "approval_event_id"}
        if set(cycle_scope) != required_scope or any(
            not isinstance(value, str) or not value.strip()
            for value in cycle_scope.values()
        ):
            raise ValueError("cycle_scope requires non-empty hypothesis_id and approval_event_id only")
    market_ids = {item.market_id for item in candidates}
    if len(market_ids) != 1:
        raise ValueError("seed candidates must share one market")
    if champion is not None and champion.market_id not in market_ids:
        raise ValueError("champion must use the same market")

    cycle_payload = {
        "controller": "independent-chronological-research-cycle-v1",
        "cycle_scope": dict(cycle_scope) if cycle_scope is not None else None,
        "seed_candidates": [item.to_dict() for item in candidates],
        "rounds": [
            {
                "dataset_fingerprint": item.dataset_fingerprint,
                "feature_version": item.feature_version,
                "fit_cutoff_utc": _utc(item.fit_cutoff_utc, "fit_cutoff_utc").isoformat(),
                "holdout_id": item.holdout_id,
                "policy_version": item.policy_version,
                "evaluated_at_utc": _utc(item.evaluated_at_utc, "evaluated_at_utc").isoformat(),
                "fixture_ids": sorted(match.match_id for match in item.matches),
                "folds": [
                    {
                        "fold_id": fold.fold_id,
                        "fit_cutoff_utc": _utc(fold.fit_cutoff_utc, "fold fit cutoff").isoformat(),
                        "evaluation_start_utc": _utc(fold.evaluation_start_utc, "fold evaluation start").isoformat(),
                        "evaluation_end_utc": _utc(fold.evaluation_end_utc, "fold evaluation end").isoformat(),
                    }
                    for fold in item.folds
                ],
            }
            for item in round_datasets
        ],
        "champion": champion.to_dict() if champion else None,
        "max_candidates_per_round": max_candidates_per_round,
        "confidence_level": confidence_level,
        "bootstrap_iterations": bootstrap_iterations,
        "bootstrap_seed": bootstrap_seed,
    }
    cycle_fingerprint = "sha256:" + hashlib.sha256(
        json.dumps(cycle_payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()

    results = []
    current = candidates
    stop_reason = "all_independent_rounds_completed"
    completed_rounds = 0
    if journal is not None:
        if not isinstance(journal, ResearchCycleJournal):
            raise ValueError("journal must be a ResearchCycleJournal")
        if not isinstance(worker_id, str) or not worker_id.strip():
            raise ValueError("worker_id is required when a durable journal is supplied")
        manifest = {
            "cycle_payload": cycle_payload,
            "seed_candidates": [item.to_dict() for item in candidates],
            "round_count": len(round_datasets),
            "minimum_total_samples": minimum_total_samples,
            "minimum_samples_per_fold": minimum_samples_per_fold,
        }
        stored = journal.create_or_get_cycle(
            cycle_fingerprint, manifest, now_utc=datetime.now(timezone.utc)
        )
        saved = journal.list_rounds(cycle_fingerprint)
        if stored["status"] in ("completed", "stopped"):
            return {
                "research_cycle_fingerprint": cycle_fingerprint,
                "controller_version": cycle_payload["controller"],
                "rounds_completed": len(saved),
                "rounds": [record["checkpoint"]["round_result"] for record in saved],
                "stop_reason": stored.get("stop_reason") or "all_independent_rounds_completed",
                "promotion_eligible": False,
                "deployment_authorized": False,
                "production_model_changed": False,
                "resumed_from_round": len(saved),
            }
        journal.acquire_lease(
            cycle_fingerprint, worker_id, now_utc=datetime.now(timezone.utc),
            lease_seconds=lease_seconds,
        )
        if len(saved) > len(round_datasets):
            raise ValueError("journal contains more checkpoints than this cycle permits")
        for record in saved:
            checkpoint = record["checkpoint"]
            results.append(checkpoint["round_result"])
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
                "controller_version": cycle_payload["controller"],
                "rounds_completed": len(results), "rounds": results,
                "stop_reason": stop_reason, "promotion_eligible": False,
                "deployment_authorized": False, "production_model_changed": False,
                "resumed_from_round": completed_rounds,
            }

    for index in range(completed_rounds, len(round_datasets)):
        dataset = round_datasets[index]

        def execute_complete_round(ensure_lease):
            nonlocal current, stop_reason
            cohort = run_registered_candidate_cohort(
                current, dataset.matches, dataset.folds, registry,
                dataset_fingerprint=dataset.dataset_fingerprint,
                feature_version=dataset.feature_version,
                fit_cutoff_utc=dataset.fit_cutoff_utc,
                holdout_id=dataset.holdout_id,
                policy_version=dataset.policy_version,
                evaluated_at_utc=dataset.evaluated_at_utc,
                champion=champion,
                minimum_total_samples=minimum_total_samples,
                minimum_samples_per_fold=minimum_samples_per_fold,
                bootstrap_iterations=bootstrap_iterations,
                confidence_level=confidence_level,
                bootstrap_seed=bootstrap_seed + index * 100_003,
            )
            if cohort.get("promotion_eligible") is not False or cohort.get("deployment_authorized") is not False:
                raise ValueError("cohort violated the research-only authorization boundary")
            round_result = {
                "round": index + 1,
                "candidate_ids": [item.candidate_id for item in current],
                "experiment_ids": list(cohort.get("experiment_ids", ())),
                "evidence_fingerprint": cohort.get("evidence_fingerprint"),
                "dataset_fingerprint": dataset.dataset_fingerprint,
                "holdout_id": dataset.holdout_id,
                "evaluation_window_end_utc": max(
                    _utc(fold.evaluation_end_utc, "evaluation_end_utc") for fold in dataset.folds
                ).isoformat(),
                "ranking": cohort.get("ranking", []),
                "cohort": cohort,
            }
            next_candidates = None
            round_stop_reason = None
            if index + 1 < len(round_datasets):
                refined = generate_refined_candidates_from_registered_cohort(
                    registry, current, cohort,
                    code_version=f"independent-cycle:{cycle_fingerprint}:round-{index + 2}",
                    max_candidates=max_candidates_per_round,
                )
                if not refined:
                    stop_reason = "no_evidence_qualified_refinements"
                    round_stop_reason = stop_reason
                else:
                    parent_ids = {item.candidate_id for item in current}
                    if any(item.parent_strategy_id not in parent_ids for item in refined):
                        raise ValueError("every refined candidate must identify a parent from the preceding evaluated cohort")
                    if len({item.candidate_id for item in refined}) != len(refined):
                        raise ValueError("refinement produced duplicate candidate identities")
                    current = tuple(refined)
                    next_candidates = current
            if journal is not None:
                ensure_lease()
                checkpoint = {
                    "round_result": {key: value for key, value in round_result.items() if key != "cohort"},
                    "next_candidates": [item.to_dict() for item in next_candidates] if next_candidates else None,
                    "stop_reason": round_stop_reason,
                }
                journal.append_round(
                    cycle_fingerprint, index + 1, checkpoint,
                    owner_id=worker_id, now_utc=datetime.now(timezone.utc),
                )
            return round_result, round_stop_reason

        round_result, round_stop_reason = _run_with_lease_heartbeat(
            execute_complete_round, journal, cycle_fingerprint, worker_id, lease_seconds,
        )
        results.append(round_result)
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
        "controller_version": cycle_payload["controller"],
        "rounds_completed": len(results),
        "rounds": results,
        "stop_reason": stop_reason,
        "resumed_from_round": completed_rounds,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
    }

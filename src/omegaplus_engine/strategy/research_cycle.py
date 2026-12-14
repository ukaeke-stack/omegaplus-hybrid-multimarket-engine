"""End-to-end orchestration for screening and durable research triage.

This cycle persists only evidence-derived research proposals. It never mutates
candidate parameters, creates experiments, starts validation, or promotes a model.
"""
from __future__ import annotations

from datetime import datetime

from omegaplus_engine.strategy.hypothesis_queue import build_research_hypothesis_queue
from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.research_controller import run_settled_evidence_screening_cycle
from omegaplus_engine.strategy.shadow import ShadowForecastLedger


def run_and_persist_research_cycle(
    ledger: ShadowForecastLedger,
    registry: ResearchHypothesisRegistry,
    market_id: str,
    candidate_ids: list[str] | tuple[str, ...],
    *,
    as_of_utc: datetime,
    minimum_settled_samples: int = 100,
    brier_degradation_threshold: float = 0.02,
    log_loss_degradation_threshold: float = 0.02,
    maximum_expected_calibration_error: float = 0.10,
) -> dict:
    """Screen settled evidence and idempotently persist eligible hypotheses.

    The registry's unique evidence fingerprint is the authoritative
    deduplication boundary. Replaying the same cycle after a process restart
    returns the same IDs and marks records as already persisted.
    """
    if not isinstance(registry, ResearchHypothesisRegistry):
        raise ValueError("registry must be a ResearchHypothesisRegistry")

    screening = run_settled_evidence_screening_cycle(
        ledger,
        market_id,
        candidate_ids,
        as_of_utc=as_of_utc,
        minimum_settled_samples=minimum_settled_samples,
        brier_degradation_threshold=brier_degradation_threshold,
        log_loss_degradation_threshold=log_loss_degradation_threshold,
        maximum_expected_calibration_error=maximum_expected_calibration_error,
    )
    queue = build_research_hypothesis_queue([screening])
    persisted = []
    for proposal in queue["proposals"]:
        hypothesis_id, inserted = registry.enqueue_with_status(proposal)
        record = registry.get(hypothesis_id)
        persisted.append({
            "hypothesis_id": hypothesis_id,
            "inserted": inserted,
            "current_status": record["current_status"],
            "source_screening_cycle_id": proposal["source_screening_cycle_id"],
        })

    return {
        "screening_cycle": screening,
        "queue_id": queue["queue_id"],
        "persisted_hypotheses": persisted,
        "new_hypothesis_count": sum(item["inserted"] for item in persisted),
        "existing_hypothesis_count": sum(not item["inserted"] for item in persisted),
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "prospective_validation_started": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }

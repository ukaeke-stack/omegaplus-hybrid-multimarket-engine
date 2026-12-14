"""Deterministic, deduplicated research-hypothesis proposals.

Proposals are queue records for human/research review. They do not alter a
candidate, create an experiment, or authorize deployment.
"""
from __future__ import annotations

import hashlib
import json
from typing import Sequence


def _digest(payload: dict) -> str:
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _validate_screening_cycle(cycle: dict) -> None:
    if not isinstance(cycle, dict):
        raise ValueError("screening cycle must be a dictionary")
    required = {
        "cycle_id", "market_id", "as_of_utc", "minimum_settled_samples",
        "thresholds", "assessments", "research_only",
        "candidate_generation_performed", "promotion_eligible", "deployment_authorized",
    }
    if not required.issubset(cycle):
        raise ValueError("screening cycle is missing required fields")
    if cycle["research_only"] is not True or cycle["candidate_generation_performed"] is not False:
        raise ValueError("screening cycle is not research-only")
    if cycle["promotion_eligible"] is not False or cycle["deployment_authorized"] is not False:
        raise ValueError("screening cycle contains an unsafe authorization flag")
    payload = {key: value for key, value in cycle.items() if key != "cycle_id"}
    expected = "screening_" + _digest(payload)[:24]
    if cycle["cycle_id"] != expected:
        raise ValueError("screening cycle integrity check failed")
    if not isinstance(cycle["assessments"], list):
        raise ValueError("screening assessments must be a list")


def build_research_hypothesis_queue(
    screening_cycles: Sequence[dict],
    *,
    previously_queued_fingerprints: Sequence[str] = (),
) -> dict:
    """Create deterministic, deduplicated proposals from verified screen cycles.

    The fingerprint is scoped to market, candidate, benchmark, and settled
    evidence. Re-running the same cycle therefore cannot enqueue a duplicate.
    Previously queued fingerprints provide caller-managed idempotency until a
    durable append-only queue store is integrated.
    """
    if not isinstance(screening_cycles, (list, tuple)):
        raise ValueError("screening_cycles must be a list or tuple")
    if not isinstance(previously_queued_fingerprints, (list, tuple, set, frozenset)):
        raise ValueError("previously_queued_fingerprints must be a sequence")
    prior = set(previously_queued_fingerprints)
    if any(not isinstance(item, str) or not item.strip() for item in prior):
        raise ValueError("previous queue fingerprints must be non-empty strings")

    proposals = []
    seen = set(prior)
    for cycle in screening_cycles:
        _validate_screening_cycle(cycle)
        for assessment in cycle["assessments"]:
            if not isinstance(assessment, dict):
                raise ValueError("each screening assessment must be a dictionary")
            status = assessment.get("status")
            if status != "research_signal":
                continue
            candidate_id = assessment.get("candidate_id")
            benchmark_id = assessment.get("benchmark_id")
            evidence_fingerprint = assessment.get("evidence_fingerprint")
            if any(not isinstance(value, str) or not value.strip()
                   for value in (cycle["market_id"], candidate_id, benchmark_id, evidence_fingerprint)):
                raise ValueError("research signal lacks stable identity or evidence fingerprint")
            sample_count = assessment.get("settled_samples")
            if isinstance(sample_count, bool) or not isinstance(sample_count, int) or sample_count < cycle["minimum_settled_samples"]:
                raise ValueError("research signal does not satisfy its declared sample floor")
            identity = {
                "market_id": cycle["market_id"],
                "candidate_id": candidate_id,
                "benchmark_id": benchmark_id,
                "evidence_fingerprint": evidence_fingerprint,
            }
            fingerprint = _digest(identity)
            if fingerprint in seen:
                continue
            seen.add(fingerprint)
            proposals.append({
                "hypothesis_id": "hypothesis_" + fingerprint[:24],
                "hypothesis_fingerprint": fingerprint,
                **identity,
                "source_screening_cycle_id": cycle["cycle_id"],
                "screening_as_of_utc": cycle["as_of_utc"],
                "settled_samples": sample_count,
                "observed_brier_score_delta": assessment.get("brier_score_delta"),
                "observed_log_loss_delta": assessment.get("log_loss_delta"),
                "observed_expected_calibration_error": assessment.get("expected_calibration_error"),
                "question": (
                    "Determine whether the observed degradation is reproducible "
                    "on an independent, later cohort and identify a testable cause."
                ),
                "required_next_step": "independent_hypothesis_review_and_prospective_validation",
                "status": "awaiting_research_review",
                "candidate_modified": False,
                "experiment_created": False,
                "promotion_eligible": False,
                "deployment_authorized": False,
            })

    queue_payload = {
        "proposals": proposals,
        "input_screening_cycle_ids": [cycle["cycle_id"] for cycle in screening_cycles],
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }
    return {
        "queue_id": "research_queue_" + _digest(queue_payload)[:24],
        **queue_payload,
    }

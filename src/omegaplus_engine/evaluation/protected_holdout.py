"""Fail-closed execution boundary for pre-registered protected holdout evaluation.

The holdout loader is deliberately a zero-argument callable: it is not invoked
until the complete append-only ledger has been verified and the exact plan has
been found in that ledger. This is an application boundary, not proof that a
caller has never inspected the holdout through another route.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from typing import Callable, TypeVar

from omegaplus_engine.evaluation.preregistered_plan import PreregisteredEvaluationPlan
from omegaplus_engine.evaluation.preregistration_ledger import (
    LedgerIntegrityError,
    PreregistrationLedger,
)

T = TypeVar("T")
R = TypeVar("R")


def _canonical(value: object) -> str:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"),
        ensure_ascii=False, allow_nan=False,
    )


def run_preregistered_holdout_evaluation(
    ledger: PreregistrationLedger,
    plan: PreregisteredEvaluationPlan,
    load_holdout: Callable[[], T],
    evaluate: Callable[[T, PreregisteredEvaluationPlan], R],
) -> R:
    """Verify exact ledger registration before loading or evaluating holdout data.

    This function fails closed for missing, malformed, mismatched, duplicated,
    or chronologically late registrations. The loader is called only after the
    full ledger chain and exact plan payload have passed verification.
    """
    if not isinstance(ledger, PreregistrationLedger):
        raise TypeError("ledger must be a PreregistrationLedger")
    if not isinstance(plan, PreregisteredEvaluationPlan):
        raise TypeError("plan must be a PreregisteredEvaluationPlan")
    if not callable(load_holdout) or not callable(evaluate):
        raise TypeError("load_holdout and evaluate must be callable")

    # Verify the entire chain before looking up the requested record.
    ledger.verify()
    matches = [
        row for row in ledger.records()
        if row["plan_id"] == plan.plan_id
    ]
    if len(matches) != 1:
        raise LedgerIntegrityError("exactly one matching preregistration record is required")

    record = matches[0]
    expected_payload = plan.to_dict()
    try:
        stored_payload = json.loads(record["plan_json"])
        stored_at = datetime.fromisoformat(
            record["registered_at_utc"].replace("Z", "+00:00")
        )
        holdout_start = datetime.fromisoformat(
            plan.holdout_start_utc.replace("Z", "+00:00")
        )
    except (AttributeError, TypeError, ValueError, json.JSONDecodeError) as exc:
        raise LedgerIntegrityError("preregistration record chronology or payload is invalid") from exc

    if _canonical(stored_payload) != _canonical(expected_payload):
        raise LedgerIntegrityError("registered plan does not exactly match the requested evaluation plan")
    if record["plan_fingerprint"] != plan.plan_fingerprint:
        raise LedgerIntegrityError("registered plan fingerprint does not match the requested plan")
    if stored_at.tzinfo is None or stored_at.utcoffset() is None:
        raise LedgerIntegrityError("ledger registration timestamp must be timezone-aware")
    if stored_at.astimezone(timezone.utc) >= holdout_start.astimezone(timezone.utc):
        raise LedgerIntegrityError("ledger registration must precede protected holdout start")

    # Critical ordering: no holdout data is requested before all checks above.
    holdout = load_holdout()
    return evaluate(holdout, plan)

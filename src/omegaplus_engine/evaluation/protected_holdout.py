"""Fail-closed execution boundary for pre-registered protected holdout evaluation.

The holdout loader is deliberately a zero-argument callable: it is not invoked
until the complete append-only ledger has been verified and the exact plan has
been found in that ledger. This is an application boundary, not proof that a
caller has never inspected the holdout through another route.
"""
from __future__ import annotations

from typing import Callable, TypeVar

from omegaplus_engine.evaluation.preregistered_plan import PreregisteredEvaluationPlan
from omegaplus_engine.evaluation.preregistration_ledger import PreregistrationLedger

T = TypeVar("T")
R = TypeVar("R")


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

    # Full-chain and exact-plan checks share one SQLite read snapshot.
    ledger.verify_plan(plan)

    # Critical ordering: no holdout data is requested before all checks above.
    holdout = load_holdout()
    return evaluate(holdout, plan)

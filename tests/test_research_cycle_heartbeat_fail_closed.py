from __future__ import annotations

import threading

import pytest

from omegaplus_engine.strategy.research_cycle import _run_with_cycle_heartbeat


class FailingJournal:
    def __init__(self):
        self.renewal_attempted = threading.Event()

    def renew_lease(self, cycle_id, worker_id, *, now_utc, lease_seconds):
        self.renewal_attempted.set()
        raise RuntimeError("simulated lease-store outage")


def test_heartbeat_failure_rejects_completed_evaluation_result():
    journal = FailingJournal()
    result_produced = threading.Event()

    def evaluation():
        # Wait until the heartbeat has actually attempted renewal and failed.
        assert journal.renewal_attempted.wait(timeout=2)
        result_produced.set()
        return {"promotion_eligible": False, "deployment_authorized": False}

    with pytest.raises(RuntimeError, match="heartbeat failed; evaluation result rejected"):
        _run_with_cycle_heartbeat(
            journal, "cycle-1", "worker-1", 1, evaluation
        )

    assert result_produced.is_set()


def test_evaluation_exception_is_preserved_when_heartbeat_succeeds():
    class HealthyJournal:
        def renew_lease(self, cycle_id, worker_id, *, now_utc, lease_seconds):
            return {"lease_owner": worker_id}

    expected = ValueError("evaluation failed")
    with pytest.raises(ValueError, match="evaluation failed"):
        _run_with_cycle_heartbeat(
            HealthyJournal(),
            "cycle-1",
            "worker-1",
            1,
            lambda: (_ for _ in ()).throw(expected),
        )

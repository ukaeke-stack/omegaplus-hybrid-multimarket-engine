from datetime import datetime, timedelta, timezone
import sqlite3

from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry
from omegaplus_engine.strategy.safety_operations import SafetyOperationOutbox
from omegaplus_engine.strategy.safety_worker import SafetyOperationWorker

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def test_worker_processes_one_request_and_returns_idle_when_empty(tmp_path):
    registry = MarketEligibilityRegistry(str(tmp_path / "worker.sqlite"))
    queue = SafetyOperationOutbox(registry)
    request = queue.enqueue("over_2_5", "suspended", reason="integrity alert",
                            actor="safety-operator", occurred_at_utc=NOW)
    worker = SafetyOperationWorker(queue, worker_id="worker-a")
    result = worker.process_one(now=NOW + timedelta(seconds=1))
    assert result["status"] == "committed"
    assert result["operation_id"] == request["operation_id"]
    assert registry.get_state("over_2_5")["state"] == "suspended"
    assert worker.process_one(now=NOW + timedelta(seconds=2)) == {
        "status": "idle", "worker_id": "worker-a"
    }
    registry.close()


def test_worker_classifies_only_transient_sqlite_lock_as_retryable():
    from omegaplus_engine.strategy.safety_worker import _is_retryable_storage_error

    assert _is_retryable_storage_error(sqlite3.OperationalError("database is locked"))
    assert _is_retryable_storage_error(sqlite3.OperationalError("database is busy"))
    assert not _is_retryable_storage_error(sqlite3.OperationalError("no such table"))
    assert not _is_retryable_storage_error(ValueError("bad input"))

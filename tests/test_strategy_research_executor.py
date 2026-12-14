from dataclasses import replace
from datetime import datetime, timezone

import pytest

from omegaplus_engine.strategy.approved_evidence import build_approved_evidence_manifest
from omegaplus_engine.strategy.execution_gateway import authorize_approved_research_execution
from omegaplus_engine.strategy.research_executor import (
    ResearchExecutionLedger,
    execute_approved_research_replay,
)
from test_strategy_approved_evidence import setup_approved_registry


STAMP = datetime(2024, 2, 6, tzinfo=timezone.utc)


def _approved():
    registry, experiment_id = setup_approved_registry()
    manifest = build_approved_evidence_manifest(registry, experiment_id)
    permit = authorize_approved_research_execution(registry, manifest)
    return registry, manifest, permit


def test_executor_persists_result_and_append_only_lifecycle():
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    calls = []
    receipt = execute_approved_research_replay(
        registry, manifest, permit, ledger,
        lambda: calls.append("called") or {"forecast_count": 12},
        run_key="replay-001", started_at_utc=STAMP, finished_at_utc=STAMP,
    )

    stored = ledger.get(receipt.run_id)
    assert receipt.status == "completed"
    assert stored["status"] == "completed"
    assert [event["status"] for event in stored["events"]] == ["started", "completed"]
    assert stored["result"] == {"forecast_count": 12}
    assert len(calls) == 1
    ledger.close()
    registry.close()


def test_executor_blocks_duplicate_run_key_before_runner_invocation():
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    calls = []
    execute_approved_research_replay(
        registry, manifest, permit, ledger,
        lambda: calls.append("first") or {"ok": True},
        run_key="same-key", started_at_utc=STAMP, finished_at_utc=STAMP,
    )
    with pytest.raises(ValueError, match="already been claimed"):
        execute_approved_research_replay(
            registry, manifest, permit, ledger,
            lambda: calls.append("duplicate") or {"ok": True},
            run_key="same-key", started_at_utc=STAMP, finished_at_utc=STAMP,
        )
    assert calls == ["first"]
    ledger.close()
    registry.close()


def test_executor_rejects_forged_permit_without_running():
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    called = []
    forged = replace(permit, candidate_id="candidate:forged")
    with pytest.raises(ValueError, match="forged or no longer matches"):
        execute_approved_research_replay(
            registry, manifest, forged, ledger,
            lambda: called.append(True) or {},
            run_key="forged", started_at_utc=STAMP,
        )
    assert called == []
    ledger.close()
    registry.close()


def test_executor_records_failure_and_blocks_automatic_retry():
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()

    def fail():
        raise RuntimeError("private details must not be persisted")

    with pytest.raises(RuntimeError):
        execute_approved_research_replay(
            registry, manifest, permit, ledger, fail,
            run_key="failed-once", started_at_utc=STAMP, finished_at_utc=STAMP,
        )
    runs = ledger._db.execute("SELECT run_id FROM research_runs").fetchall()
    stored = ledger.get(runs[0]["run_id"])
    assert stored["status"] == "failed"
    assert stored["events"][-1]["payload"] == {"error_type": "RuntimeError"}
    with pytest.raises(ValueError, match="already been claimed"):
        execute_approved_research_replay(
            registry, manifest, permit, ledger, lambda: {"retry": True},
            run_key="failed-once", started_at_utc=STAMP, finished_at_utc=STAMP,
        )
    ledger.close()
    registry.close()


def test_interrupted_run_is_listed_and_explicit_review_blocks_relisting():
    from omegaplus_engine.strategy.research_executor import review_interrupted_research_run

    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    run_id = ledger.reserve(permit, "crashed-run", started_at_utc=STAMP)
    assert [item["run_id"] for item in ledger.list_interrupted()] == [run_id]

    review_id = review_interrupted_research_run(
        registry, manifest, permit, ledger, run_id,
        actor="reviewer-1", reason="Inspected worker state; do not replay uncertain callback.",
        reviewed_at_utc=STAMP,
    )
    assert review_id.startswith("run_review_")
    assert ledger.list_interrupted() == []
    with pytest.raises(Exception):
        review_interrupted_research_run(
            registry, manifest, permit, ledger, run_id,
            actor="reviewer-1", reason="duplicate review", reviewed_at_utc=STAMP,
        )
    ledger.close()
    registry.close()


def test_interrupted_review_rejects_forged_permit():
    from omegaplus_engine.strategy.research_executor import review_interrupted_research_run

    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    run_id = ledger.reserve(permit, "crashed-forged", started_at_utc=STAMP)
    forged = replace(permit, candidate_id="candidate:forged")
    with pytest.raises(ValueError, match="forged or no longer matches"):
        review_interrupted_research_run(
            registry, manifest, forged, ledger, run_id,
            actor="reviewer-1", reason="must not be accepted", reviewed_at_utc=STAMP,
        )
    assert ledger.list_interrupted()
    ledger.close()
    registry.close()


def test_completed_result_fingerprint_is_recomputed_and_tampering_detected():
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    receipt = execute_approved_research_replay(
        registry, manifest, permit, ledger, lambda: {"score": 0.71},
        run_key="integrity-check", started_at_utc=STAMP, finished_at_utc=STAMP,
    )
    assert ledger.verify_result(receipt.run_id)["valid"] is True
    # Simulate out-of-band database tampering by an actor able to alter schema.
    ledger._db.execute("DROP TRIGGER research_run_results_no_update")
    ledger._db.execute(
        "UPDATE research_run_results SET result_json=? WHERE run_id=?",
        ('{"score":0.99}', receipt.run_id),
    )
    report = ledger.verify_result(receipt.run_id)
    assert report["valid"] is False
    assert report["expected_fingerprint"] != report["actual_fingerprint"]
    ledger.close()
    registry.close()


def test_monitoring_summary_classifies_runs_and_detects_interrupted_work():
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    completed = execute_approved_research_replay(
        registry, manifest, permit, ledger, lambda: {"ok": True},
        run_key="monitor-completed", started_at_utc=STAMP, finished_at_utc=STAMP,
    )
    with pytest.raises(RuntimeError):
        execute_approved_research_replay(
            registry, manifest, permit, ledger,
            lambda: (_ for _ in ()).throw(RuntimeError("not persisted")),
            run_key="monitor-failed", started_at_utc=STAMP, finished_at_utc=STAMP,
        )
    interrupted_id = ledger.reserve(permit, "monitor-interrupted", started_at_utc=STAMP)

    summary = ledger.monitoring_summary()
    assert summary["total_runs"] == 3
    assert summary["status_counts"] == {"running": 1, "completed": 1, "failed": 1}
    assert summary["failed_by_error_type"] == {"RuntimeError": 1}
    assert summary["interrupted_run_ids"] == [interrupted_id]
    assert summary["reviewed_no_retry_count"] == 0
    assert summary["result_integrity_failure_run_ids"] == []
    assert summary["healthy"] is False
    assert [r["run_id"] for r in ledger.list_runs()] == sorted(r["run_id"] for r in ledger.list_runs())
    ledger.close()
    registry.close()


def test_monitoring_summary_reports_result_integrity_failure():
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    receipt = execute_approved_research_replay(
        registry, manifest, permit, ledger, lambda: {"score": 0.4},
        run_key="monitor-integrity", started_at_utc=STAMP, finished_at_utc=STAMP,
    )
    ledger._db.execute("DROP TRIGGER research_run_results_no_update")
    ledger._db.execute(
        "UPDATE research_run_results SET result_json=? WHERE run_id=?",
        ('{"score":0.8}', receipt.run_id),
    )
    summary = ledger.monitoring_summary()
    assert summary["result_integrity_failure_run_ids"] == [receipt.run_id]
    assert summary["healthy"] is False
    ledger.close()
    registry.close()

def test_monitoring_summary_excludes_reviewed_running_records_from_alerts():
    from omegaplus_engine.strategy.research_executor import review_interrupted_research_run

    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    run_id = ledger.reserve(permit, "reviewed-monitor-run", started_at_utc=STAMP)
    review_interrupted_research_run(
        registry, manifest, permit, ledger, run_id,
        actor="operator", reason="Explicitly reviewed; do not retry.", reviewed_at_utc=STAMP,
    )
    summary = ledger.monitoring_summary()
    assert summary["status_counts"]["running"] == 1
    assert summary["interrupted_run_ids"] == []
    assert summary["reviewed_no_retry_count"] == 1
    assert summary["alerts"] == []
    assert summary["healthy"] is True
    ledger.close()
    registry.close()


def test_monitoring_summary_emits_deterministic_warning_and_critical_alerts():
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    with pytest.raises(RuntimeError):
        execute_approved_research_replay(
            registry, manifest, permit, ledger,
            lambda: (_ for _ in ()).throw(RuntimeError("not persisted")),
            run_key="alert-failure", started_at_utc=STAMP, finished_at_utc=STAMP,
        )
    interrupted_id = ledger.reserve(permit, "alert-interrupted", started_at_utc=STAMP)
    summary = ledger.monitoring_summary()
    assert summary["alerts"] == [
        {"severity": "critical", "code": "interrupted_run", "run_id": interrupted_id},
        {"severity": "warning", "code": "execution_failed",
         "run_id": next(r["run_id"] for r in ledger.list_runs() if r["status"] == "failed"),
         "error_type": "RuntimeError"},
    ]
    ledger.close()
    registry.close()

def test_audit_snapshot_is_deterministic_and_verifiable():
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    receipt = execute_approved_research_replay(
        registry, manifest, permit, ledger, lambda: {"score": 0.73},
        run_key="audit-snapshot", started_at_utc=STAMP, finished_at_utc=STAMP,
    )
    first = ledger.export_audit_snapshot()
    second = ledger.export_audit_snapshot()
    assert first == second
    assert first["snapshot"]["runs"][0]["run_id"] == receipt.run_id
    assert ResearchExecutionLedger.verify_audit_snapshot(first)["valid"] is True

    altered = {
        "snapshot": {
            **first["snapshot"],
            "runs": [{**first["snapshot"]["runs"][0], "status": "failed"}],
        },
        "fingerprint": first["fingerprint"],
    }
    report = ResearchExecutionLedger.verify_audit_snapshot(altered)
    assert report["valid"] is False
    assert report["expected_fingerprint"] != report["actual_fingerprint"]
    ledger.close()
    registry.close()


def test_audit_snapshot_verifier_rejects_invalid_envelopes():
    assert ResearchExecutionLedger.verify_audit_snapshot({}) == {
        "valid": False, "reason": "invalid snapshot envelope"
    }
    assert ResearchExecutionLedger.verify_audit_snapshot({
        "snapshot": {"schema_version": 99}, "fingerprint": "sha256:abc"
    }) == {"valid": False, "reason": "unsupported snapshot schema"}


def test_audit_snapshot_uses_one_sqlite_read_snapshot_during_concurrent_writes(tmp_path, monkeypatch):
    database = tmp_path / "audit-ledger.sqlite"
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger(database)
    ledger._db.execute("PRAGMA journal_mode=WAL")
    second = ResearchExecutionLedger(database)
    existing = ledger.reserve(permit, "existing-run", started_at_utc=STAMP)

    original_list_runs = ledger.list_runs
    created = {}

    def create_and_review_run_after_snapshot_is_pinned():
        new_run = second.reserve(permit, "concurrent-run", started_at_utc=STAMP)
        second.record_review(
            new_run,
            actor="reviewer",
            reason="Concurrent review after snapshot began.",
            reviewed_at_utc=STAMP,
        )
        created["run_id"] = new_run
        return original_list_runs()

    monkeypatch.setattr(ledger, "list_runs", create_and_review_run_after_snapshot_is_pinned)
    exported = ledger.export_audit_snapshot()

    # The export sees the pre-write database state: neither the new run nor
    # its review may leak into the same snapshot independently.
    assert [run["run_id"] for run in exported["snapshot"]["runs"]] == [existing]
    assert exported["snapshot"]["reviews"] == []
    assert ResearchExecutionLedger.verify_audit_snapshot(exported)["valid"] is True

    # A later export sees both committed records together.
    monkeypatch.setattr(ledger, "list_runs", original_list_runs)
    later = ledger.export_audit_snapshot()
    assert created["run_id"] in [run["run_id"] for run in later["snapshot"]["runs"]]
    assert [review["run_id"] for review in later["snapshot"]["reviews"]] == [created["run_id"]]

    second.close()
    ledger.close()
    registry.close()


def test_monitoring_summary_uses_one_sqlite_read_snapshot_during_concurrent_writes(tmp_path, monkeypatch):
    database = tmp_path / "monitoring-ledger.sqlite"
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger(database)
    ledger._db.execute("PRAGMA journal_mode=WAL")
    second = ResearchExecutionLedger(database)
    existing = ledger.reserve(permit, "existing-monitor-run", started_at_utc=STAMP)

    original_list_runs = ledger.list_runs
    created = {}

    def create_and_review_run_after_snapshot_is_pinned():
        new_run = second.reserve(permit, "concurrent-monitor-run", started_at_utc=STAMP)
        second.record_review(
            new_run,
            actor="reviewer",
            reason="Concurrent review after monitoring snapshot began.",
            reviewed_at_utc=STAMP,
        )
        created["run_id"] = new_run
        return original_list_runs()

    monkeypatch.setattr(ledger, "list_runs", create_and_review_run_after_snapshot_is_pinned)
    summary = ledger.monitoring_summary()

    # The summary must reflect the pre-write state across all queried tables.
    assert summary["total_runs"] == 1
    assert summary["status_counts"] == {"running": 1, "completed": 0, "failed": 0}
    assert summary["interrupted_run_ids"] == [existing]
    assert summary["reviewed_no_retry_count"] == 0

    monkeypatch.setattr(ledger, "list_runs", original_list_runs)
    later = ledger.monitoring_summary()
    assert later["total_runs"] == 2
    assert later["status_counts"] == {"running": 2, "completed": 0, "failed": 0}
    assert later["interrupted_run_ids"] == [existing]
    assert later["reviewed_no_retry_count"] == 1
    assert created["run_id"] not in later["interrupted_run_ids"]

    second.close()
    ledger.close()
    registry.close()



def test_monitoring_snapshot_rolls_back_read_transaction_after_inspection_error(monkeypatch):
    registry, manifest, permit = _approved()
    ledger = ResearchExecutionLedger()
    execute_approved_research_replay(
        registry, manifest, permit, ledger, lambda: {"score": 0.73},
        run_key="monitor-rollback", started_at_utc=STAMP, finished_at_utc=STAMP,
    )

    original_verify = ledger.verify_result

    def fail_during_snapshot(_run_id):
        raise RuntimeError("simulated monitoring inspection failure")

    monkeypatch.setattr(ledger, "verify_result", fail_during_snapshot)
    with pytest.raises(RuntimeError, match="simulated monitoring inspection failure"):
        ledger.monitoring_summary()

    # A failed read-only snapshot must not leave the connection inside a
    # transaction or poison later monitoring calls.
    assert ledger._db.in_transaction is False
    monkeypatch.setattr(ledger, "verify_result", original_verify)
    summary = ledger.monitoring_summary()
    assert summary["total_runs"] == 1
    assert summary["status_counts"] == {"running": 0, "completed": 1, "failed": 0}
    assert summary["healthy"] is True

    ledger.close()
    registry.close()

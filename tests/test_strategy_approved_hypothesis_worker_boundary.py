from datetime import datetime, timezone
import hashlib
import json
import sqlite3
import threading

import pytest

from omegaplus_engine.strategy.approved_hypothesis_jobs import (
    bind_approved_hypothesis_executor,
    enqueue_approved_hypothesis_job,
)
from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry, _utc
from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue
from omegaplus_engine.strategy.research_job_worker import run_research_job_batch

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


def proposal():
    identity = {
        "market_id": "over_2_5",
        "candidate_id": "candidate-worker-test",
        "benchmark_id": "baseline-v1",
        "evidence_fingerprint": "sha256:" + "f" * 64,
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "hypothesis_id": "hypothesis_" + fingerprint[:24],
        "hypothesis_fingerprint": fingerprint,
        **identity,
        "source_screening_cycle_id": "screening_worker_test",
        "screening_as_of_utc": "2026-12-01T00:00:00Z",
        "settled_samples": 150,
        "question": "Validate the frozen hypothesis on a later independent cohort.",
        "required_next_step": "independent_hypothesis_review_and_prospective_validation",
        "status": "awaiting_research_review",
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }


def approved_job(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    hypothesis_id = registry.enqueue(proposal(), created_at_utc=NOW)
    registry.record_review(
        hypothesis_id,
        "approved_for_validation",
        actor="independent-reviewer",
        note="Protocol and frozen evidence identity checked.",
        occurred_at_utc=NOW,
    )
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
    )
    return registry, queue, job


def test_worker_executes_only_through_current_human_approval_guard(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    executed = []
    domain_executor = lambda payload: executed.append(payload["hypothesis_id"]) or {
        "hypothesis_id": payload["hypothesis_id"],
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
    }
    guarded = bind_approved_hypothesis_executor(registry, domain_executor)

    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW, max_jobs=1
    )

    assert result["jobs_claimed"] == 1
    assert len(result["jobs_completed"]) == 1
    assert executed == [job["payload"]["hypothesis_id"]]
    assert queue.get_job(job["job_id"])["status"] == "completed"
    registry.close()


def test_worker_fails_closed_on_forged_approval_snapshot(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    original = job["payload"]
    forged = {**original, "approval": {**original["approval"], "actor": "system"}}
    queue.enqueue(
        "forged-validation-job",
        "forged-approval-snapshot",
        forged,
        scheduled_at_utc=NOW,
        now_utc=NOW,
    )
    executed = []
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: executed.append(payload["hypothesis_id"]) or {
            "research_only": True,
            "candidate_modified": False,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
        },
    )

    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW, max_jobs=2
    )

    assert result["jobs_claimed"] == 2
    assert len(result["jobs_completed"]) == 1
    assert len(result["jobs_failed_or_requeued"]) == 1
    assert executed == [original["hypothesis_id"]]
    assert queue.get_job("forged-validation-job")["status"] == "queued"
    registry.close()

def test_worker_rejects_executor_result_claiming_candidate_mutation(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: {
            "research_only": True,
            "candidate_modified": True,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
        },
    )

    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW, max_jobs=1
    )

    assert result["jobs_completed"] == []
    assert len(result["jobs_failed_or_requeued"]) == 1
    assert queue.get_job(job["job_id"])["status"] == "queued"
    registry.close()


def test_revoked_approval_is_append_only_and_blocks_queued_worker(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_before = registry.get(hypothesis_id)["events"][-1]

    registry.revoke_approval(
        hypothesis_id,
        actor="independent-reviewer",
        note="New evidence invalidated the approval.",
        occurred_at_utc=NOW.replace(second=1),
    )

    lifecycle = registry.get(hypothesis_id)
    assert lifecycle["current_status"] == "approval_revoked"
    assert lifecycle["events"][-2] == approval_before
    assert lifecycle["events"][-1]["actor"] == "independent-reviewer"
    assert lifecycle["events"][-1]["note"] == "New evidence invalidated the approval."

    executed = []
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: executed.append(payload["hypothesis_id"]) or {
            "research_only": True,
            "candidate_modified": False,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
        },
    )
    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded,
        now_utc=NOW.replace(second=2), max_jobs=1,
    )

    assert result["jobs_completed"] == []
    assert len(result["jobs_failed_or_requeued"]) == 1
    assert executed == []
    assert queue.get_job(job["job_id"])["status"] == "failed"
    assert registry.get(hypothesis_id)["current_status"] == "approval_revoked"
    assert queue.list_events(job["job_id"])[-1]["event_type"] == "failed_permanently"

    try:
        registry.revoke_approval(
            hypothesis_id,
            actor="independent-reviewer",
            note="Duplicate revocation must fail.",
            occurred_at_utc=NOW.replace(second=3),
        )
    except ValueError as exc:
        assert "only currently approved" in str(exc)
    else:
        raise AssertionError("revoked approval was allowed to be revoked twice")
    registry.close()




def test_revocation_during_computation_discards_result_without_holding_registry_lock(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    second_connection = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = job["payload"]["hypothesis_id"]
    executed = []

    def compute_only(payload):
        executed.append(payload["hypothesis_id"])
        # A second connection must be able to revoke while computation runs.
        second_connection.revoke_approval(
            hypothesis_id,
            actor="independent-reviewer",
            note="Approval withdrawn while research was computing.",
            occurred_at_utc=NOW.replace(second=1),
        )
        return {
            "research_only": True,
            "candidate_modified": False,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
        }

    guarded = bind_approved_hypothesis_executor(registry, compute_only)
    result = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded,
        now_utc=NOW.replace(second=2), max_jobs=1,
    )

    assert executed == [hypothesis_id]
    assert result["jobs_completed"] == []
    assert len(result["jobs_failed_or_requeued"]) == 1
    assert queue.get_job(job["job_id"])["status"] == "failed"
    assert queue.list_events(job["job_id"])[-1]["event_type"] == "failed_permanently"
    assert registry.get(hypothesis_id)["current_status"] == "approval_revoked"
    second_connection.close()
    registry.close()



def test_existing_registry_database_migrates_without_losing_approval_history(tmp_path):
    database = tmp_path / "legacy-hypotheses.sqlite"
    item = proposal()
    created = "2026-12-14T00:00:00Z"
    approved = "2026-12-14T00:00:01Z"
    connection = sqlite3.connect(database)
    connection.executescript("""
        CREATE TABLE research_hypotheses (
            hypothesis_id TEXT PRIMARY KEY,
            hypothesis_fingerprint TEXT NOT NULL UNIQUE,
            proposal_json TEXT NOT NULL,
            created_at_utc TEXT NOT NULL
        );
        CREATE TABLE research_hypothesis_events (
            event_id TEXT PRIMARY KEY,
            hypothesis_id TEXT NOT NULL REFERENCES research_hypotheses(hypothesis_id),
            status TEXT NOT NULL CHECK(status IN (
                'awaiting_research_review','approved_for_validation','rejected'
            )),
            actor TEXT NOT NULL,
            note TEXT NOT NULL,
            occurred_at_utc TEXT NOT NULL
        );
    """)
    connection.execute(
        "INSERT INTO research_hypotheses VALUES (?, ?, ?, ?)",
        (item["hypothesis_id"], item["hypothesis_fingerprint"], json.dumps(item, sort_keys=True), created),
    )
    connection.executemany(
        "INSERT INTO research_hypothesis_events VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("legacy-created", item["hypothesis_id"], "awaiting_research_review", "system", "proposal persisted", created),
            ("legacy-approved", item["hypothesis_id"], "approved_for_validation", "reviewer", "approved", approved),
        ],
    )
    connection.commit()
    connection.close()

    registry = ResearchHypothesisRegistry(database)
    before = registry.get(item["hypothesis_id"])
    assert [event["event_id"] for event in before["events"]] == [
        "legacy-created", "legacy-approved"
    ]
    registry.revoke_approval(
        item["hypothesis_id"],
        actor="reviewer",
        note="Approval withdrawn after migration.",
        occurred_at_utc=NOW.replace(second=2),
    )
    after = registry.get(item["hypothesis_id"])
    assert after["current_status"] == "approval_revoked"
    assert [event["event_id"] for event in after["events"][:2]] == [
        "legacy-created", "legacy-approved"
    ]

    # The migration must restore the append-only protections and ordering index,
    # not merely copy rows into a table that happens to accept the new status.
    schema_objects = registry._connection.execute(
        "SELECT type, name FROM sqlite_master WHERE name IN ("
        "'research_hypothesis_events_no_update', "
        "'research_hypothesis_events_no_delete', "
        "'idx_research_hypothesis_events_order')"
    ).fetchall()
    assert {(row["type"], row["name"]) for row in schema_objects} == {
        ("trigger", "research_hypothesis_events_no_update"),
        ("trigger", "research_hypothesis_events_no_delete"),
        ("index", "idx_research_hypothesis_events_order"),
    }
    assert registry._connection.execute("PRAGMA foreign_key_check").fetchall() == []
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute(
            "UPDATE research_hypothesis_events SET note = 'tampered' "
            "WHERE event_id = 'legacy-approved'"
        )
    registry.close()

def test_lifecycle_timestamp_ordering_uses_utc_instants_at_fractional_precision(tmp_path):
    review_registry = ResearchHypothesisRegistry(tmp_path / "fractional-review.sqlite")
    review_hypothesis_id = review_registry.enqueue(
        proposal(), created_at_utc=NOW
    )
    fractional_review_time = NOW.replace(microsecond=1)
    review_registry.record_review(
        review_hypothesis_id,
        "approved_for_validation",
        actor="independent-reviewer",
        note="Approval follows proposal creation by one microsecond.",
        occurred_at_utc=fractional_review_time,
    )
    assert review_registry.get(review_hypothesis_id)["current_status"] == "approved_for_validation"
    review_registry.close()

    revoke_registry, _queue, job = approved_job(tmp_path)
    fractional_revocation_time = NOW.replace(microsecond=1)
    revoke_registry.revoke_approval(
        job["payload"]["hypothesis_id"],
        actor="independent-reviewer",
        note="Revocation follows approval by one microsecond.",
        occurred_at_utc=fractional_revocation_time,
    )
    lifecycle = revoke_registry.get(job["payload"]["hypothesis_id"])
    assert lifecycle["current_status"] == "approval_revoked"
    assert lifecycle["events"][-1]["occurred_at_utc"].endswith(".000001Z")
    revoke_registry.close()



def test_utc_timestamp_serialization_is_fixed_to_microsecond_precision():
    whole_second = _utc(NOW)
    one_microsecond = _utc(NOW.replace(microsecond=1))

    assert whole_second == "2026-12-14T00:00:00.000000Z"
    assert one_microsecond == "2026-12-14T00:00:00.000001Z"
    assert whole_second < one_microsecond

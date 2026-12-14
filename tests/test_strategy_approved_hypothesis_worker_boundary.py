from datetime import datetime, timezone
import hashlib
import json
import sqlite3
import threading
from types import MappingProxyType

import pytest

from omegaplus_engine.strategy.approved_hypothesis_jobs import (
    bind_approved_hypothesis_executor,
    bind_approved_hypothesis_expired_lease_guard,
    enqueue_approved_hypothesis_job,
)
from omegaplus_engine.strategy.hypothesis_registry import (
    ApprovalAuthorizationError,
    ResearchHypothesisRegistry,
    _utc,
)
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
            "hypothesis_id": payload["hypothesis_id"],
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
            "hypothesis_id": payload["hypothesis_id"],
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



def test_approved_executor_accepts_read_only_mapping_results(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    result_payload = MappingProxyType({
        "hypothesis_id": job["payload"]["hypothesis_id"],
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
        "evaluation_fingerprint": "sha256:" + "c" * 64,
    })
    guarded = bind_approved_hypothesis_executor(registry, lambda payload: result_payload)

    output = run_research_job_batch(
        queue, "approved-hypothesis-worker", guarded, now_utc=NOW, max_jobs=1
    )

    assert len(output["jobs_completed"]) == 1
    accepted = registry.get_accepted_result(
        job["payload"]["hypothesis_id"], job["payload"]["approval"]["event_id"]
    )
    assert accepted is not None
    assert accepted["result"]["evaluation_fingerprint"] == "sha256:" + "c" * 64
    registry.close()



def test_result_acceptance_is_durable_idempotent_and_ordered_before_revocation(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_event_id = job["payload"]["approval"]["event_id"]
    accepted_result = {
        "hypothesis_id": hypothesis_id,
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
        "evaluation_fingerprint": "sha256:" + "a" * 64,
    }

    with pytest.raises(ValueError, match="cannot precede its approval"):
        registry.accept_result(
            hypothesis_id, approval_event_id, accepted_result,
            accepted_at_utc=NOW.replace(day=13),
        )
    with pytest.raises(ValueError, match="hypothesis identity"):
        registry.accept_result(
            hypothesis_id, approval_event_id,
            {**accepted_result, "hypothesis_id": "another-hypothesis"},
            accepted_at_utc=NOW,
        )
    missing_identity = dict(accepted_result)
    missing_identity.pop("hypothesis_id")
    with pytest.raises(ValueError, match="must include the matching approved hypothesis identity"):
        registry.accept_result(
            hypothesis_id, approval_event_id, missing_identity, accepted_at_utc=NOW
        )
    with pytest.raises(ValueError, match="must include the matching approved hypothesis identity"):
        registry.accept_result(
            hypothesis_id, approval_event_id,
            {**accepted_result, "hypothesis_id": " "}, accepted_at_utc=NOW,
        )

    first = registry.accept_result(
        hypothesis_id, approval_event_id, MappingProxyType(accepted_result),
        accepted_at_utc=NOW
    )
    repeated = registry.accept_result(
        hypothesis_id, approval_event_id, accepted_result,
        accepted_at_utc=NOW.replace(second=10),
    )
    assert repeated["result_id"] == first["result_id"]
    assert repeated["result_fingerprint"] == first["result_fingerprint"]
    assert registry.get_accepted_result(hypothesis_id, approval_event_id)["result"] == accepted_result

    # Accepted results must survive closing and reopening the registry.
    registry.close()
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    restored = registry.get_accepted_result(hypothesis_id, approval_event_id)
    assert restored is not None
    assert restored["result_id"] == first["result_id"]
    assert restored["result"] == accepted_result

    # The acceptance transaction is the canonical commit point. A later
    # revocation cannot retroactively invalidate a result already accepted.
    registry.revoke_approval(
        hypothesis_id,
        actor="independent-reviewer",
        note="Approval withdrawn after result acceptance.",
        occurred_at_utc=NOW.replace(second=1),
    )
    replay = registry.accept_result(
        hypothesis_id, approval_event_id, accepted_result, accepted_at_utc=NOW
    )
    assert replay["result_id"] == first["result_id"]
    assert registry.get(hypothesis_id)["current_status"] == "approval_revoked"

    altered = {**accepted_result, "evaluation_fingerprint": "sha256:" + "b" * 64}
    with pytest.raises(ValueError, match="different accepted result"):
        registry.accept_result(hypothesis_id, approval_event_id, altered, accepted_at_utc=NOW)

    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute(
            "UPDATE research_hypothesis_results SET result_json = '{}' WHERE result_id = ?",
            (first["result_id"],),
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute(
            "DELETE FROM research_hypothesis_results WHERE result_id = ?",
            (first["result_id"],),
        )
    registry.close()



def test_worker_recovers_durable_acceptance_after_crash_and_later_revocation(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_event_id = job["payload"]["approval"]["event_id"]
    executions = []

    def compute(payload):
        executions.append(payload["hypothesis_id"])
        return {
            "hypothesis_id": payload["hypothesis_id"],
            "research_only": True,
            "candidate_modified": False,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
            "evaluation_fingerprint": "sha256:" + "d" * 64,
        }

    guarded = bind_approved_hypothesis_executor(registry, compute)

    # Simulate a worker dying after durable acceptance but before queue completion.
    accepted_result = guarded(job["payload"])
    assert registry.get_accepted_result(hypothesis_id, approval_event_id)["result"] == accepted_result
    assert queue.get_job(job["job_id"])["status"] == "queued"

    registry.revoke_approval(
        hypothesis_id,
        actor="independent-reviewer",
        note="Approval withdrawn after acceptance; reconcile prior commit.",
        occurred_at_utc=NOW.replace(second=1),
    )

    recovered = run_research_job_batch(
        queue, "replacement-worker", guarded,
        now_utc=NOW.replace(second=2), max_jobs=1,
    )

    assert len(recovered["jobs_completed"]) == 1
    assert recovered["jobs_failed_or_requeued"] == []
    assert executions == [hypothesis_id]
    assert queue.get_job(job["job_id"])["status"] == "completed"
    assert registry.get_accepted_result(hypothesis_id, approval_event_id)["result"] == accepted_result
    assert registry.get(hypothesis_id)["current_status"] == "approval_revoked"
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


@pytest.mark.parametrize("first_writer", ["acceptance", "revocation"])
def test_result_acceptance_and_revocation_serialize_across_connections(tmp_path, first_writer):
    registry, _queue, job = approved_job(tmp_path)
    second_registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_event_id = job["payload"]["approval"]["event_id"]
    accepted_result = {
        "hypothesis_id": hypothesis_id,
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
        "evaluation_fingerprint": "sha256:" + "e" * 64,
    }

    lock_acquired = threading.Event()
    competing_write_attempted = threading.Event()
    release_first_writer = threading.Event()
    outcomes = {"first": [], "second": []}
    errors = {"first": [], "second": []}

    class GatedConnection:
        """Pause one writer only after SQLite has granted its write lock."""

        def __init__(self, connection, *, first_writer_connection):
            self._connection = connection
            self._first_writer_connection = first_writer_connection

        def execute(self, sql, *args):
            if sql == "BEGIN IMMEDIATE":
                if self._first_writer_connection:
                    cursor = self._connection.execute(sql, *args)
                    lock_acquired.set()
                    release_first_writer.wait(timeout=10)
                    return cursor
                competing_write_attempted.set()
            return self._connection.execute(sql, *args)

        def __getattr__(self, name):
            return getattr(self._connection, name)

    first_registry, second_writer_registry = (
        (registry, second_registry)
        if first_writer == "acceptance"
        else (second_registry, registry)
    )
    first_registry._connection = GatedConnection(
        first_registry._connection, first_writer_connection=True
    )
    second_writer_registry._connection = GatedConnection(
        second_writer_registry._connection, first_writer_connection=False
    )

    def accept():
        accepting_registry = first_registry if first_writer == "acceptance" else second_writer_registry
        return accepting_registry.accept_result(
            hypothesis_id, approval_event_id, accepted_result, accepted_at_utc=NOW
        )

    def revoke():
        revoking_registry = first_registry if first_writer == "revocation" else second_writer_registry
        return revoking_registry.revoke_approval(
            hypothesis_id,
            actor="independent-reviewer",
            note="Concurrent revocation serialization test.",
            occurred_at_utc=NOW.replace(second=1),
        )

    first_operation, second_operation = (
        (accept, revoke) if first_writer == "acceptance" else (revoke, accept)
    )

    def run(label, operation):
        try:
            outcomes[label].append(operation())
        except Exception as exc:
            errors[label].append(exc)

    first_thread = threading.Thread(target=run, args=("first", first_operation))
    second_thread = threading.Thread(target=run, args=("second", second_operation))
    first_thread.start()
    try:
        assert lock_acquired.wait(timeout=5), (
            "first writer did not acquire SQLite write lock"
        )
        second_thread.start()
        assert competing_write_attempted.wait(timeout=5), (
            "competing writer did not attempt its transaction"
        )
    finally:
        # Always release the gated transaction, including when a synchronization
        # assertion fails, so a regression cannot strand background test threads.
        release_first_writer.set()
        first_thread.join(timeout=10)
        if second_thread.ident is not None:
            second_thread.join(timeout=10)

    assert not first_thread.is_alive()
    assert not second_thread.is_alive()
    assert errors["first"] == []
    assert len(outcomes["first"]) == 1

    if first_writer == "acceptance":
        assert errors["second"] == []
        assert len(outcomes["second"]) == 1
        accepted = registry.get_accepted_result(hypothesis_id, approval_event_id)
        assert accepted is not None
        assert accepted["result"] == accepted_result
        assert registry.get(hypothesis_id)["current_status"] == "approval_revoked"
    else:
        assert outcomes["second"] == []
        assert len(errors["second"]) == 1
        assert isinstance(errors["second"][0], ApprovalAuthorizationError)
        assert registry.get_accepted_result(hypothesis_id, approval_event_id) is None
        assert registry.get(hypothesis_id)["current_status"] == "approval_revoked"

    second_registry.close()
    registry.close()



def test_expired_approved_job_reclaims_only_after_durable_result_acceptance(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_event_id = job["payload"]["approval"]["event_id"]
    guard = bind_approved_hypothesis_expired_lease_guard(registry)

    claimed = queue.claim_next(
        "original-worker", now_utc=NOW, lease_seconds=1
    )
    assert claimed is not None
    expired_at = NOW.replace(second=2)

    # An expired lease without a durable accepted result is ambiguous and stays
    # running; it must not be handed to a second executor.
    assert queue.claim_next(
        "replacement-worker", now_utc=expired_at, lease_seconds=30,
        expired_lease_guard=guard,
    ) is None
    assert queue.get_job(job["job_id"])["status"] == "running"

    accepted_result = {
        "hypothesis_id": hypothesis_id,
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
        "evaluation_fingerprint": "sha256:" + "9" * 64,
    }
    registry.accept_result(
        hypothesis_id, approval_event_id, accepted_result,
        accepted_at_utc=NOW.replace(second=1),
    )

    # Once the canonical result exists, reclaiming is safe: the guarded
    # executor replays this exact result and does not invoke research again.
    recovered = queue.claim_next(
        "replacement-worker", now_utc=expired_at, lease_seconds=30,
        expired_lease_guard=guard,
    )
    assert recovered is not None
    assert recovered["job_id"] == job["job_id"]
    assert recovered["attempts"] == 2
    assert recovered["status"] == "running"
    registry.close()



def test_worker_threads_approved_result_guard_into_expired_lease_claim(tmp_path):
    registry, queue, job = approved_job(tmp_path)
    hypothesis_id = job["payload"]["hypothesis_id"]
    approval_event_id = job["payload"]["approval"]["event_id"]
    executions = []

    def compute(payload):
        executions.append(payload["hypothesis_id"])
        return {
            "hypothesis_id": hypothesis_id,
            "research_only": True,
            "candidate_modified": False,
            "experiment_created": False,
            "promotion_eligible": False,
            "deployment_authorized": False,
            "production_model_changed": False,
            "evaluation_fingerprint": "sha256:" + "f" * 64,
        }

    guarded_executor = bind_approved_hypothesis_executor(registry, compute)
    lease_guard = bind_approved_hypothesis_expired_lease_guard(registry)
    claimed = queue.claim_next("original-worker", now_utc=NOW, lease_seconds=1)
    assert claimed is not None

    # Simulate a crash after the registry accepted the result, before queue completion.
    accepted = guarded_executor(job["payload"])
    assert queue.get_job(job["job_id"])["status"] == "running"
    recovered = run_research_job_batch(
        queue,
        "replacement-worker",
        guarded_executor,
        now_utc=NOW.replace(second=2),
        max_jobs=1,
        lease_seconds=30,
        expired_lease_guard=lease_guard,
    )

    assert recovered["jobs_claimed"] == 1
    assert len(recovered["jobs_completed"]) == 1
    assert queue.get_job(job["job_id"])["status"] == "completed"
    assert executions == [hypothesis_id]
    assert registry.get_accepted_result(hypothesis_id, approval_event_id)["result"] == accepted
    registry.close()

from datetime import datetime, timedelta, timezone
import hashlib
import json
import sqlite3
import threading
import time

import pytest

from omegaplus_engine.strategy.approved_hypothesis_jobs import (
    bind_approved_hypothesis_executor,
    enqueue_approved_hypothesis_job,
)
from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry
from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue

NOW = datetime(2026, 12, 14, tzinfo=timezone.utc)


def make_proposal():
    identity = {
        "market_id": "over_2_5",
        "candidate_id": "candidate-a",
        "benchmark_id": "baseline-v1",
        "evidence_fingerprint": "sha256:" + "b" * 64,
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return {
        "hypothesis_id": "hypothesis_" + fingerprint[:24],
        "hypothesis_fingerprint": fingerprint,
        **identity,
        "source_screening_cycle_id": "screening_test",
        "screening_as_of_utc": "2026-12-01T00:00:00Z",
        "settled_samples": 150,
        "question": "Test reproducibility on an independent later cohort.",
        "required_next_step": "independent_hypothesis_review_and_prospective_validation",
        "status": "awaiting_research_review",
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
    }


def test_only_human_approved_hypothesis_can_be_enqueued(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    proposal = make_proposal()
    hypothesis_id = registry.enqueue(proposal, created_at_utc=NOW)

    with pytest.raises(ValueError, match="explicitly approved"):
        enqueue_approved_hypothesis_job(
            queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
        )

    registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-1",
        note="Independent holdout protocol reviewed.", occurred_at_utc=NOW,
    )
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
    )
    assert job["status"] == "queued"
    assert job["payload"]["job_type"] == "approved_hypothesis_validation"
    assert job["payload"]["approval"]["actor"] == "reviewer-1"
    assert job["payload"]["promotion_eligible"] is False
    registry.close()


def test_guarded_executor_rechecks_registry_approval_and_exact_snapshot(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    proposal = make_proposal()
    hypothesis_id = registry.enqueue(proposal, created_at_utc=NOW)
    registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-1",
        note="Approved after protocol review.", occurred_at_utc=NOW,
    )
    queue = ResearchJobQueue(tmp_path / "jobs.sqlite")
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id, scheduled_at_utc=NOW, now_utc=NOW
    )
    seen = []
    guarded = bind_approved_hypothesis_executor(
        registry,
        lambda payload: seen.append(payload["hypothesis_id"]) or {
            "ok": True, "hypothesis_id": payload["hypothesis_id"],
            "research_only": True, "candidate_modified": False,
            "experiment_created": False, "promotion_eligible": False,
            "deployment_authorized": False, "production_model_changed": False,
        },
    )
    assert guarded(job["payload"]) == {
        "ok": True, "hypothesis_id": hypothesis_id,
        "research_only": True, "candidate_modified": False,
        "experiment_created": False, "promotion_eligible": False,
        "deployment_authorized": False, "production_model_changed": False,
    }
    assert seen == [hypothesis_id]

    forged = {**job["payload"], "proposal": {**proposal, "candidate_id": "forged"}}
    with pytest.raises(ValueError, match="immutable registry"):
        guarded(forged)

    forged_approval = {**job["payload"], "approval": {**job["payload"]["approval"], "actor": "system"}}
    with pytest.raises(ValueError, match="current human approval"):
        guarded(forged_approval)
    registry.close()


def test_guarded_executor_rejects_wrong_job_type_and_unsafe_flags(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    guarded = bind_approved_hypothesis_executor(registry, lambda payload: {"ok": True})
    with pytest.raises(ValueError, match="unsupported"):
        guarded({"schema_version": 1, "job_type": "arbitrary"})
    with pytest.raises(ValueError, match="unsafe authorization"):
        guarded({
            "schema_version": 1, "job_type": "approved_hypothesis_validation",
            "research_only": True, "candidate_modified": False, "experiment_created": False,
            "promotion_eligible": True, "deployment_authorized": False,
            "production_model_changed": False,
        })
    registry.close()

def test_registry_does_not_allow_post_approval_reversal(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    proposal = make_proposal()
    hypothesis_id = registry.enqueue(proposal, created_at_utc=NOW)
    registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-1",
        note="Approved after protocol review.", occurred_at_utc=NOW,
    )

    with pytest.raises(ValueError, match="only hypotheses awaiting review"):
        registry.record_review(
            hypothesis_id, "rejected", actor="reviewer-2",
            note="Attempted post-approval reversal.", occurred_at_utc=NOW,
        )

    record = registry.get(hypothesis_id)
    assert record["current_status"] == "approved_for_validation"
    assert [event["status"] for event in record["events"]] == [
        "awaiting_research_review", "approved_for_validation"
    ]
    registry.close()


def test_human_revocation_is_append_only_terminal_and_blocks_reapproval(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-1",
        note="Approved after protocol review.", occurred_at_utc=NOW,
    )
    revoked_at = NOW.replace(hour=1)
    event_id = registry.revoke_approval(
        hypothesis_id, actor="reviewer-2", note="Evidence integrity concern.",
        occurred_at_utc=revoked_at,
    )
    record = registry.get(hypothesis_id)
    assert record["current_status"] == "approval_revoked"
    assert [event["status"] for event in record["events"]] == [
        "awaiting_research_review", "approved_for_validation", "approval_revoked"
    ]
    assert record["events"][-1]["event_id"] == event_id
    with pytest.raises(ValueError, match="currently approved"):
        registry.revoke_approval(
            hypothesis_id, actor="reviewer-3", note="Second revocation.",
            occurred_at_utc=revoked_at.replace(hour=2),
        )
    with pytest.raises(ValueError, match="awaiting review"):
        registry.record_review(
            hypothesis_id, "approved_for_validation", actor="reviewer-3",
            note="Attempt to reapprove.", occurred_at_utc=revoked_at.replace(hour=2),
        )
    registry.close()


def test_approval_expiry_policy_is_persisted_and_enforced(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    expiry = NOW.replace(hour=2)
    approval_id = registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-expiry",
        note="Approval limited to the validation window.",
        occurred_at_utc=NOW, expires_at_utc=expiry,
    )

    policy = registry.get_approval_expiry_policy(approval_id)
    assert policy["policy_type"] == "expires_at"
    assert policy["expires_at_utc"] == expiry.isoformat().replace("+00:00", "Z")
    assert policy["legacy"] is False
    registry.assert_current_approval(
        hypothesis_id, approval_id, now_utc=NOW.replace(hour=1, minute=59)
    )
    with pytest.raises(ValueError, match="expired"):
        registry.assert_current_approval(
            hypothesis_id, approval_id, now_utc=expiry
        )
    registry.close()

    reopened = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    restored = reopened.get_approval_expiry_policy(approval_id)
    assert restored["policy_type"] == "expires_at"
    assert restored["expires_at_utc"] == policy["expires_at_utc"]
    reopened.close()


def test_new_approval_without_expiry_persists_explicit_no_expiry(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    approval_id = registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-no-expiry",
        note="Explicitly approved without an expiry date.", occurred_at_utc=NOW,
    )
    policy = registry.get_approval_expiry_policy(approval_id)
    assert policy["policy_type"] == "no_expiry"
    assert policy["expires_at_utc"] is None
    assert policy["legacy"] is False
    registry.assert_current_approval(
        hypothesis_id, approval_id, now_utc=NOW.replace(year=2030)
    )
    registry.close()


def test_legacy_approval_without_policy_is_reported_as_legacy_no_expiry(tmp_path):
    database = tmp_path / "legacy-hypotheses.sqlite"
    proposal = make_proposal()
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
                'awaiting_research_review','approved_for_validation','rejected','approval_revoked'
            )),
            actor TEXT NOT NULL,
            note TEXT NOT NULL,
            occurred_at_utc TEXT NOT NULL
        );
    """)
    connection.execute(
        "INSERT INTO research_hypotheses VALUES (?, ?, ?, ?)",
        (proposal["hypothesis_id"], proposal["hypothesis_fingerprint"],
         json.dumps(proposal, sort_keys=True), NOW.isoformat().replace("+00:00", "Z")),
    )
    connection.executemany(
        "INSERT INTO research_hypothesis_events VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("legacy-created", proposal["hypothesis_id"], "awaiting_research_review",
             "system", "proposal persisted", NOW.isoformat().replace("+00:00", "Z")),
            ("legacy-approval", proposal["hypothesis_id"], "approved_for_validation",
             "reviewer-legacy", "Legacy-compatible approval.",
             NOW.isoformat().replace("+00:00", "Z")),
        ],
    )
    connection.commit()
    connection.close()

    registry = ResearchHypothesisRegistry(database)
    policy = registry.get_approval_expiry_policy("legacy-approval")
    assert policy["policy_type"] == "no_expiry"
    assert policy["legacy"] is True
    # Legacy approvals intentionally have no policy row. The absence of a
    # row is the compatibility signal; an UPDATE matching zero rows must not
    # be mistaken for an append-only trigger firing.
    policy_rows = registry._connection.execute(
        "SELECT COUNT(*) FROM research_approval_expiry_policies "
        "WHERE approval_event_id = 'legacy-approval'"
    ).fetchone()[0]
    assert policy_rows == 0
    registry.close()


def test_approval_expiry_must_be_after_approval_timestamp(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    with pytest.raises(ValueError, match="later than"):
        registry.record_review(
            hypothesis_id, "approved_for_validation", actor="reviewer-invalid-expiry",
            note="Invalid expiry.", occurred_at_utc=NOW, expires_at_utc=NOW,
        )
    assert registry.get(hypothesis_id)["current_status"] == "awaiting_research_review"
    registry.close()


def _approved_registry_with_expiry(database, *, approved_at, expires_at):
    registry = ResearchHypothesisRegistry(database)
    hypothesis_id = registry.enqueue(
        make_proposal(), created_at_utc=approved_at
    )
    approval_id = registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-atomic",
        note="Bounded research authorization.",
        occurred_at_utc=approved_at, expires_at_utc=expires_at,
    )
    return registry, hypothesis_id, approval_id


def _safe_research_result(hypothesis_id):
    return {
        "hypothesis_id": hypothesis_id,
        "research_only": True,
        "candidate_modified": False,
        "experiment_created": False,
        "promotion_eligible": False,
        "deployment_authorized": False,
        "production_model_changed": False,
        "summary": "independent validation result",
    }


def test_atomic_result_acceptance_rejects_expired_approval_and_replays_prior_acceptance(tmp_path, monkeypatch):
    database = tmp_path / "atomic-expiry.sqlite"
    approved_at = NOW
    expires_at = NOW.replace(hour=1)
    registry, hypothesis_id, approval_id = _approved_registry_with_expiry(
        database, approved_at=approved_at, expires_at=expires_at
    )
    result = _safe_research_result(hypothesis_id)

    clock = lambda value=None: expires_at.isoformat().replace("+00:00", "Z")
    monkeypatch.setattr(
        "omegaplus_engine.strategy.hypothesis_registry._utc", clock
    )
    with pytest.raises(ValueError, match="expired before result acceptance"):
        registry.accept_result(hypothesis_id, approval_id, result)
    assert registry.get_accepted_result(hypothesis_id, approval_id) is None

    before_expiry = expires_at - timedelta(microseconds=1)
    monkeypatch.setattr(
        "omegaplus_engine.strategy.hypothesis_registry._utc",
        lambda value=None: before_expiry.isoformat().replace("+00:00", "Z"),
    )
    accepted = registry.accept_result(hypothesis_id, approval_id, result)
    assert accepted["result"] == result

    # A result committed while approval was valid remains the canonical result;
    # replay after expiry returns that same durable record, not a new acceptance.
    monkeypatch.setattr(
        "omegaplus_engine.strategy.hypothesis_registry._utc", clock
    )
    replay = registry.accept_result(hypothesis_id, approval_id, result)
    assert replay["result_id"] == accepted["result_id"]
    registry.close()


def test_atomic_acceptance_uses_time_after_sqlite_write_lock_wait(tmp_path):
    database = tmp_path / "atomic-expiry-lock.sqlite"
    approved_at = datetime.now(timezone.utc) - timedelta(seconds=5)
    expires_at = datetime.now(timezone.utc) + timedelta(milliseconds=350)
    registry, hypothesis_id, approval_id = _approved_registry_with_expiry(
        database, approved_at=approved_at, expires_at=expires_at
    )
    blocker = ResearchHypothesisRegistry(database)
    blocker._connection.execute("BEGIN IMMEDIATE")
    started = threading.Event()
    outcomes = []

    def attempt_acceptance():
        started.set()
        try:
            registry.accept_result(
                hypothesis_id, approval_id, _safe_research_result(hypothesis_id)
            )
        except Exception as exc:
            outcomes.append(exc)
        else:
            outcomes.append("accepted")

    worker = threading.Thread(target=attempt_acceptance)
    worker.start()
    assert started.wait(timeout=2)
    time.sleep(0.6)
    blocker._connection.execute("COMMIT")
    worker.join(timeout=3)

    assert not worker.is_alive()
    assert len(outcomes) == 1
    assert isinstance(outcomes[0], ValueError)
    assert "expired before result acceptance" in str(outcomes[0])
    assert registry.get_accepted_result(hypothesis_id, approval_id) is None
    blocker.close()
    registry.close()



def test_revocation_committed_first_prevents_atomic_result_acceptance(tmp_path):
    database = tmp_path / "revocation-first.sqlite"
    approved_at = datetime.now(timezone.utc) - timedelta(seconds=2)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    registry, hypothesis_id, approval_id = _approved_registry_with_expiry(
        database, approved_at=approved_at, expires_at=expires_at
    )
    revoker = ResearchHypothesisRegistry(database)

    revoker.revoke_approval(
        hypothesis_id, actor="reviewer-revoker",
        note="Authorization withdrawn before acceptance.",
    )
    with pytest.raises(ValueError, match="no longer current"):
        registry.accept_result(
            hypothesis_id, approval_id, _safe_research_result(hypothesis_id)
        )
    assert registry.get_accepted_result(hypothesis_id, approval_id) is None
    revoker.close()
    registry.close()


def test_result_accepted_first_remains_canonical_after_later_revocation(tmp_path):
    database = tmp_path / "acceptance-first.sqlite"
    approved_at = datetime.now(timezone.utc) - timedelta(seconds=2)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    registry, hypothesis_id, approval_id = _approved_registry_with_expiry(
        database, approved_at=approved_at, expires_at=expires_at
    )
    revoker = ResearchHypothesisRegistry(database)
    result = _safe_research_result(hypothesis_id)

    accepted = registry.accept_result(hypothesis_id, approval_id, result)
    revoker.revoke_approval(
        hypothesis_id, actor="reviewer-revoker",
        note="Authorization withdrawn after acceptance.",
    )
    replay = registry.accept_result(hypothesis_id, approval_id, result)

    assert replay["result_id"] == accepted["result_id"]
    assert replay["result"] == result
    assert revoker.get(hypothesis_id)["current_status"] == "approval_revoked"
    revoker.close()
    registry.close()



def test_legacy_event_table_migration_preserves_foreign_keys_for_new_ledgers(tmp_path):
    database = tmp_path / "pre-revocation-schema.sqlite"
    proposal = make_proposal()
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
        (proposal["hypothesis_id"], proposal["hypothesis_fingerprint"],
         json.dumps(proposal, sort_keys=True), NOW.isoformat().replace("+00:00", "Z")),
    )
    connection.executemany(
        "INSERT INTO research_hypothesis_events VALUES (?, ?, ?, ?, ?, ?)",
        [
            ("old-created", proposal["hypothesis_id"], "awaiting_research_review",
             "system", "proposal persisted", NOW.isoformat().replace("+00:00", "Z")),
            ("old-approved", proposal["hypothesis_id"], "approved_for_validation",
             "reviewer-old", "Approved on legacy schema.", NOW.isoformat().replace("+00:00", "Z")),
        ],
    )
    connection.commit()
    connection.close()

    registry = ResearchHypothesisRegistry(database)
    assert registry.get(proposal["hypothesis_id"])["current_status"] == "approved_for_validation"
    assert registry.get_approval_expiry_policy("old-approved")["legacy"] is True

    # The table rebuild must restore append-only protections as well as its
    # schema and foreign-key relationships.
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute(
            "UPDATE research_hypothesis_events SET note = ? WHERE event_id = ?",
            ("tampered", "old-approved"),
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute(
            "DELETE FROM research_hypothesis_events WHERE event_id = ?",
            ("old-approved",),
        )
    assert registry.get_approval_expiry_policy("old-approved")["legacy"] is True

    foreign_key_errors = registry._connection.execute("PRAGMA foreign_key_check").fetchall()
    assert foreign_key_errors == []
    for table in ("research_approval_expiry_policies", "research_hypothesis_results"):
        references = registry._connection.execute(
            f"PRAGMA foreign_key_list({table})"
        ).fetchall()
        assert any(row["table"] == "research_hypothesis_events" for row in references)

    # Reopening must be idempotent and retain valid references after migration.
    registry.close()
    reopened = ResearchHypothesisRegistry(database)
    assert reopened._connection.execute("PRAGMA foreign_key_check").fetchall() == []
    assert reopened.get(proposal["hypothesis_id"])["current_status"] == "approved_for_validation"
    reopened.close()



def test_atomic_acceptance_rejects_result_without_exact_hypothesis_identity(tmp_path):
    database = tmp_path / "missing-result-identity.sqlite"
    approved_at = datetime.now(timezone.utc) - timedelta(seconds=2)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    registry, hypothesis_id, approval_id = _approved_registry_with_expiry(
        database, approved_at=approved_at, expires_at=expires_at
    )
    result = _safe_research_result(hypothesis_id)
    result.pop("hypothesis_id")

    with pytest.raises(ValueError, match="exact approved hypothesis"):
        registry.accept_result(hypothesis_id, approval_id, result)
    assert registry.get_accepted_result(hypothesis_id, approval_id) is None
    registry.close()

def test_atomic_acceptance_rejects_approval_event_from_another_hypothesis(tmp_path):
    database = tmp_path / "cross-hypothesis-approval.sqlite"
    approved_at = datetime.now(timezone.utc) - timedelta(seconds=2)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    registry, hypothesis_id, _approval_id = _approved_registry_with_expiry(
        database, approved_at=approved_at, expires_at=expires_at
    )

    other_proposal = make_proposal()
    other_proposal["candidate_id"] = "candidate-b"
    identity = {
        key: other_proposal[key]
        for key in ("market_id", "candidate_id", "benchmark_id", "evidence_fingerprint")
    }
    fingerprint = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    other_proposal["hypothesis_fingerprint"] = fingerprint
    other_proposal["hypothesis_id"] = "hypothesis_" + fingerprint[:24]
    other_hypothesis_id = registry.enqueue(
        other_proposal, created_at_utc=approved_at
    )
    other_approval_id = registry.record_review(
        other_hypothesis_id, "approved_for_validation",
        actor="reviewer-second", note="Separate hypothesis approval.",
        occurred_at_utc=approved_at, expires_at_utc=expires_at,
    )

    with pytest.raises(ValueError, match="no longer current"):
        registry.accept_result(
            hypothesis_id, other_approval_id, _safe_research_result(hypothesis_id)
        )
    assert registry.get_accepted_result(hypothesis_id, other_approval_id) is None
    registry.close()


def test_worker_replays_durable_result_after_restart_and_later_revocation(tmp_path):
    database = tmp_path / "worker-restart-replay.sqlite"
    approved_at = datetime.now(timezone.utc) - timedelta(seconds=2)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    registry, hypothesis_id, _approval_id = _approved_registry_with_expiry(
        database, approved_at=approved_at, expires_at=expires_at
    )
    queue = ResearchJobQueue(tmp_path / "worker-restart-jobs.sqlite")
    job = enqueue_approved_hypothesis_job(
        queue, registry, hypothesis_id,
        scheduled_at_utc=approved_at, now_utc=approved_at,
    )
    calls = []
    first_worker = bind_approved_hypothesis_executor(
        registry,
        lambda payload: calls.append(payload["hypothesis_id"])
        or _safe_research_result(payload["hypothesis_id"]),
    )
    accepted = first_worker(job["payload"])
    assert calls == [hypothesis_id]
    registry.close()

    reopened = ResearchHypothesisRegistry(database)
    reopened.revoke_approval(
        hypothesis_id, actor="reviewer-after-restart",
        note="Approval withdrawn after result was durably accepted.",
    )
    replay_calls = []
    restarted_worker = bind_approved_hypothesis_executor(
        reopened,
        lambda payload: replay_calls.append(payload["hypothesis_id"])
        or pytest.fail("executor must not run when a durable result already exists"),
    )

    replayed = restarted_worker(job["payload"])
    assert replayed == accepted
    assert replay_calls == []
    assert reopened.get(hypothesis_id)["current_status"] == "approval_revoked"
    reopened.close()


def _race_result_acceptance(registries, hypothesis_id, approval_id, results):
    barrier = threading.Barrier(len(registries))
    outcomes = [None] * len(registries)

    def accept(index):
        try:
            barrier.wait(timeout=3)
            outcomes[index] = registries[index].accept_result(
                hypothesis_id, approval_id, results[index]
            )
        except Exception as exc:
            outcomes[index] = exc

    workers = [
        threading.Thread(target=accept, args=(index,))
        for index in range(len(registries))
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=5)
    assert all(not worker.is_alive() for worker in workers)
    return outcomes


def test_concurrent_identical_result_acceptance_is_idempotent_across_connections(tmp_path):
    database = tmp_path / "concurrent-identical-acceptance.sqlite"
    approved_at = datetime.now(timezone.utc) - timedelta(seconds=2)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    first, hypothesis_id, approval_id = _approved_registry_with_expiry(
        database, approved_at=approved_at, expires_at=expires_at
    )
    second = ResearchHypothesisRegistry(database)
    result = _safe_research_result(hypothesis_id)

    outcomes = _race_result_acceptance(
        [first, second], hypothesis_id, approval_id, [result, result]
    )

    assert all(isinstance(item, dict) for item in outcomes)
    assert outcomes[0]["result_id"] == outcomes[1]["result_id"]
    assert first.get_accepted_result(hypothesis_id, approval_id)["result"] == result
    second.close()
    first.close()


def test_concurrent_conflicting_result_acceptance_has_one_canonical_winner(tmp_path):
    database = tmp_path / "concurrent-conflicting-acceptance.sqlite"
    approved_at = datetime.now(timezone.utc) - timedelta(seconds=2)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    first, hypothesis_id, approval_id = _approved_registry_with_expiry(
        database, approved_at=approved_at, expires_at=expires_at
    )
    second = ResearchHypothesisRegistry(database)
    first_result = _safe_research_result(hypothesis_id)
    second_result = {**first_result, "summary": "different competing result"}

    outcomes = _race_result_acceptance(
        [first, second], hypothesis_id, approval_id,
        [first_result, second_result],
    )

    accepted = [item for item in outcomes if isinstance(item, dict)]
    rejected = [item for item in outcomes if isinstance(item, ValueError)]
    assert len(accepted) == 1
    assert len(rejected) == 1
    assert "different accepted result" in str(rejected[0])
    persisted = first.get_accepted_result(hypothesis_id, approval_id)
    assert persisted["result"] in [first_result, second_result]
    assert persisted["result_id"] == accepted[0]["result_id"]
    second.close()
    first.close()



def test_concurrent_revocation_and_result_acceptance_have_serializable_outcome(tmp_path):
    database = tmp_path / "concurrent-revocation-acceptance.sqlite"
    approved_at = datetime.now(timezone.utc) - timedelta(seconds=2)
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=5)
    accepter, hypothesis_id, approval_id = _approved_registry_with_expiry(
        database, approved_at=approved_at, expires_at=expires_at
    )
    revoker = ResearchHypothesisRegistry(database)
    result = _safe_research_result(hypothesis_id)
    barrier = threading.Barrier(2)
    outcomes = {}

    def accept():
        try:
            barrier.wait(timeout=3)
            outcomes["accept"] = accepter.accept_result(
                hypothesis_id, approval_id, result
            )
        except Exception as exc:
            outcomes["accept"] = exc

    def revoke():
        try:
            barrier.wait(timeout=3)
            outcomes["revoke"] = revoker.revoke_approval(
                hypothesis_id, actor="reviewer-race",
                note="Concurrent withdrawal test.",
            )
        except Exception as exc:
            outcomes["revoke"] = exc

    workers = [threading.Thread(target=accept), threading.Thread(target=revoke)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=5)

    assert all(not worker.is_alive() for worker in workers)
    assert set(outcomes) == {"accept", "revoke"}
    accepted = outcomes["accept"]
    revoked = outcomes["revoke"]
    persisted = accepter.get_accepted_result(hypothesis_id, approval_id)
    current = accepter.get(hypothesis_id)["current_status"]

    if isinstance(accepted, dict):
        # Acceptance acquired the SQLite write lock first. Revocation may then
        # append, but cannot erase or replace the already committed result.
        assert isinstance(revoked, str)
        assert persisted["result_id"] == accepted["result_id"]
        assert persisted["result"] == result
        assert current == "approval_revoked"
    else:
        # Revocation acquired the write lock first. Acceptance must fail closed.
        assert isinstance(accepted, (ValueError, RuntimeError))
        assert isinstance(revoked, str)
        assert persisted is None
        assert current == "approval_revoked"

    revoker.close()
    accepter.close()



def _set_legacy_event_timestamp_with_offset(registry, hypothesis_id, status):
    # Simulate a pre-existing ISO-8601 event stored with a non-UTC offset.
    # Event history is normally immutable; the trigger is disabled only to
    # construct this legacy-fixture condition.
    registry._connection.execute("DROP TRIGGER research_hypothesis_events_no_update")
    registry._connection.execute(
        "UPDATE research_hypothesis_events SET occurred_at_utc = ? "
        "WHERE hypothesis_id = ? AND status = ?",
        ("2026-12-14T01:00:00+01:00", hypothesis_id, status),
    )
    registry._connection.execute("""
        CREATE TRIGGER research_hypothesis_events_no_update
        BEFORE UPDATE ON research_hypothesis_events
        BEGIN SELECT RAISE(ABORT, 'hypothesis events are append-only'); END
    """)


def test_review_chronology_compares_instants_not_iso8601_strings(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    _set_legacy_event_timestamp_with_offset(
        registry, hypothesis_id, "awaiting_research_review"
    )

    # 00:30Z is later than 01:00+01:00 (00:00Z), despite sorting earlier
    # as text. The review must be accepted as chronologically valid.
    review_at = datetime(2026, 12, 14, 0, 30, tzinfo=timezone.utc)
    event_id = registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-1",
        note="Offset-aware chronology check.", occurred_at_utc=review_at,
    )
    assert registry.get(hypothesis_id)["events"][-1]["event_id"] == event_id
    registry.close()


def test_revocation_chronology_compares_instants_not_iso8601_strings(tmp_path):
    registry = ResearchHypothesisRegistry(tmp_path / "hypotheses.sqlite")
    hypothesis_id = registry.enqueue(make_proposal(), created_at_utc=NOW)
    registry.record_review(
        hypothesis_id, "approved_for_validation", actor="reviewer-1",
        note="Approval for offset-aware chronology check.", occurred_at_utc=NOW,
    )
    _set_legacy_event_timestamp_with_offset(
        registry, hypothesis_id, "approved_for_validation"
    )

    revoke_at = datetime(2026, 12, 14, 0, 30, tzinfo=timezone.utc)
    event_id = registry.revoke_approval(
        hypothesis_id, actor="reviewer-2",
        note="Offset-aware revocation chronology check.",
        occurred_at_utc=revoke_at,
    )
    assert registry.get(hypothesis_id)["events"][-1]["event_id"] == event_id
    registry.close()

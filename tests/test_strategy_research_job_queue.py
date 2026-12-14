from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.research_job_queue import ResearchJobQueue

UTC = timezone.utc
NOW = datetime(2026, 12, 14, tzinfo=UTC)


def make_queue(tmp_path):
    return ResearchJobQueue(tmp_path / "jobs.sqlite3")


def test_enqueue_is_idempotent_and_rejects_payload_collision(tmp_path):
    queue = make_queue(tmp_path)
    first = queue.enqueue("job-1", "cycle:abc", {"cycle": "abc"},
                          scheduled_at_utc=NOW, now_utc=NOW)
    again = queue.enqueue("job-1", "cycle:abc", {"cycle": "abc"},
                          scheduled_at_utc=NOW, now_utc=NOW)
    assert first["job_id"] == again["job_id"]
    with pytest.raises(ValueError, match="idempotency key"):
        queue.enqueue("job-2", "cycle:abc", {"cycle": "different"},
                      scheduled_at_utc=NOW, now_utc=NOW)


def test_claim_is_atomic_and_only_one_worker_gets_due_job(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {"manifest": "frozen"},
                  scheduled_at_utc=NOW, now_utc=NOW)
    claimed = queue.claim_next("worker-a", now_utc=NOW)
    assert claimed["status"] == "running"
    assert claimed["attempts"] == 1
    assert queue.claim_next("worker-b", now_utc=NOW) is None


def test_future_jobs_are_not_claimed_early(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW + timedelta(minutes=5),
                  now_utc=NOW)
    assert queue.claim_next("worker-a", now_utc=NOW) is None


def test_failure_uses_retry_delay_then_becomes_terminal(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW,
                  max_attempts=2)
    queue.claim_next("worker-a", now_utc=NOW)
    retried = queue.fail("job-1", "worker-a", "temporary", now_utc=NOW,
                         retry_delay_seconds=30)
    assert retried["status"] == "queued"
    assert queue.claim_next("worker-b", now_utc=NOW + timedelta(seconds=29)) is None
    queue.claim_next("worker-b", now_utc=NOW + timedelta(seconds=30))
    failed = queue.fail("job-1", "worker-b", "permanent", now_utc=NOW + timedelta(seconds=30))
    assert failed["status"] == "failed"
    assert failed["attempts"] == 2


def test_expired_lease_is_reclaimed_and_attempt_budget_enforced(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW,
                  max_attempts=2)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)
    reclaimed = queue.claim_next("worker-b", now_utc=NOW + timedelta(seconds=11), lease_seconds=10)
    assert reclaimed["lease_owner"] == "worker-b"
    assert reclaimed["attempts"] == 2
    assert queue.claim_next("worker-c", now_utc=NOW + timedelta(seconds=22)) is None
    assert queue.get_job("job-1")["status"] == "failed"


def test_expired_or_wrong_worker_cannot_complete(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)
    with pytest.raises(RuntimeError, match="active job lease owner"):
        queue.complete("job-1", "worker-b", now_utc=NOW)
    with pytest.raises(RuntimeError, match="expired"):
        queue.complete("job-1", "worker-a", now_utc=NOW + timedelta(seconds=10))


def test_events_are_append_only_audit_history(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    queue.complete("job-1", "worker-a", now_utc=NOW, result={"rounds": 2})
    events = queue.list_events("job-1")
    assert [event["event_type"] for event in events] == ["enqueued", "claimed", "completed"]
    assert events[-1]["details"]["result"] == {"rounds": 2}


def test_memory_database_is_rejected_for_durable_queue():
    with pytest.raises(ValueError, match="file-backed"):
        ResearchJobQueue(":memory:")


def test_live_owner_can_renew_lease_and_event_is_audited(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)

    renewed_at = NOW + timedelta(seconds=5)
    renewed = queue.renew_lease(
        "job-1", "worker-a", now_utc=renewed_at, lease_seconds=30
    )
    assert renewed["lease_expires_utc"] == (renewed_at + timedelta(seconds=30)).isoformat()
    events = queue.list_events("job-1")
    assert events[-1]["event_type"] == "lease_renewed"
    assert events[-1]["worker_id"] == "worker-a"
    assert events[-1]["details"]["previous_lease_expires_utc"] == (
        NOW + timedelta(seconds=10)
    ).isoformat()


def test_wrong_or_expired_owner_cannot_renew_lease(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)

    with pytest.raises(RuntimeError, match="active job lease owner"):
        queue.renew_lease("job-1", "worker-b", now_utc=NOW + timedelta(seconds=1))
    with pytest.raises(RuntimeError, match="expired"):
        queue.renew_lease("job-1", "worker-a", now_utc=NOW + timedelta(seconds=10))


@pytest.mark.parametrize("lease_seconds", [0, 3601, True])
def test_lease_renewal_rejects_invalid_duration(tmp_path, lease_seconds):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    with pytest.raises(ValueError, match="lease_seconds"):
        queue.renew_lease(
            "job-1", "worker-a", now_utc=NOW, lease_seconds=lease_seconds
        )


def test_checkpoints_are_durable_ordered_and_idempotent_after_reopen(tmp_path):
    database = tmp_path / "jobs.sqlite3"
    queue = ResearchJobQueue(database)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)

    first = queue.save_checkpoint(
        "job-1", "worker-a", "fold-1",
        {"completed_folds": 1, "evidence_fingerprint": "sha256:abc"},
        now_utc=NOW + timedelta(seconds=1),
    )
    repeated = queue.save_checkpoint(
        "job-1", "worker-a", "fold-1",
        {"evidence_fingerprint": "sha256:abc", "completed_folds": 1},
        now_utc=NOW + timedelta(seconds=2),
    )
    second = queue.save_checkpoint(
        "job-1", "worker-a", "fold-2",
        {"completed_folds": 2, "evidence_fingerprint": "sha256:def"},
        now_utc=NOW + timedelta(seconds=3),
    )

    reopened = ResearchJobQueue(database)
    assert first["sequence"] == 1
    assert repeated["checkpoint_id"] == first["checkpoint_id"]
    assert repeated["fingerprint"] == first["fingerprint"]
    assert second["sequence"] == 2
    assert reopened.get_latest_checkpoint("job-1")["payload"]["completed_folds"] == 2
    assert [item["checkpoint_key"] for item in reopened.list_checkpoints("job-1")] == [
        "fold-1", "fold-2"
    ]
    checkpoint_events = [
        event for event in reopened.list_events("job-1")
        if event["event_type"] == "checkpoint_saved"
    ]
    assert len(checkpoint_events) == 2


def test_checkpoint_key_cannot_be_reused_for_different_evidence(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    queue.save_checkpoint("job-1", "worker-a", "fold-1", {"score": 0.2}, now_utc=NOW)
    with pytest.raises(ValueError, match="different checkpoint data"):
        queue.save_checkpoint("job-1", "worker-a", "fold-1", {"score": 0.9}, now_utc=NOW)


def test_checkpoint_requires_current_live_lease_owner(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW, lease_seconds=10)
    with pytest.raises(RuntimeError, match="active job lease owner"):
        queue.save_checkpoint("job-1", "worker-b", "fold-1", {"done": True}, now_utc=NOW)
    with pytest.raises(RuntimeError, match="expired"):
        queue.save_checkpoint(
            "job-1", "worker-a", "fold-1", {"done": True},
            now_utc=NOW + timedelta(seconds=10),
        )
    assert queue.list_checkpoints("job-1") == []


def test_checkpoint_rejects_invalid_or_non_finite_data(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    with pytest.raises(ValueError, match="checkpoint_key"):
        queue.save_checkpoint("job-1", "worker-a", " ", {}, now_utc=NOW)
    with pytest.raises(ValueError, match="finite JSON"):
        queue.save_checkpoint("job-1", "worker-a", "fold-1", {"score": float("nan")}, now_utc=NOW)


def test_checkpoint_lookup_rejects_unknown_job(tmp_path):
    queue = make_queue(tmp_path)
    with pytest.raises(KeyError):
        queue.get_latest_checkpoint("missing")
    with pytest.raises(KeyError):
        queue.list_checkpoints("missing")


def test_checkpoints_reject_direct_update_and_delete(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    checkpoint = queue.save_checkpoint(
        "job-1", "worker-a", "fold-1", {"score": 0.2}, now_utc=NOW
    )

    import sqlite3
    with sqlite3.connect(queue.database) as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute(
                "UPDATE research_job_checkpoints SET payload_json=? WHERE checkpoint_id=?",
                ('{"score":0.9}', checkpoint["checkpoint_id"]),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute(
                "DELETE FROM research_job_checkpoints WHERE checkpoint_id=?",
                (checkpoint["checkpoint_id"],),
            )


def test_checkpoint_reads_detect_out_of_band_payload_tampering(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    queue.save_checkpoint(
        "job-1", "worker-a", "fold-1", {"score": 0.2}, now_utc=NOW
    )

    import sqlite3
    with sqlite3.connect(queue.database) as db:
        db.execute("DROP TRIGGER research_job_checkpoints_no_update")
        db.execute(
            "UPDATE research_job_checkpoints SET payload_json=? WHERE job_id=?",
            ('{"score":0.9}', "job-1"),
        )

    with pytest.raises(ValueError, match="fingerprint verification failed"):
        queue.get_latest_checkpoint("job-1")
    with pytest.raises(ValueError, match="fingerprint verification failed"):
        queue.list_checkpoints("job-1")


def test_checkpoint_fingerprint_binds_metadata_not_only_payload(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    queue.save_checkpoint("job-1", "worker-a", "fold-1", {"score": 0.2}, now_utc=NOW)

    import sqlite3
    with sqlite3.connect(queue.database) as db:
        db.execute("DROP TRIGGER research_job_checkpoints_no_update")
        db.execute(
            "UPDATE research_job_checkpoints SET checkpoint_key=? WHERE job_id=?",
            ("rewritten-fold", "job-1"),
        )

    with pytest.raises(ValueError, match="fingerprint verification failed"):
        queue.get_latest_checkpoint("job-1")


def test_checkpoint_history_detects_deleted_checkpoint_against_audit_events(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    queue.save_checkpoint("job-1", "worker-a", "fold-1", {"score": 0.2}, now_utc=NOW)
    queue.save_checkpoint(
        "job-1", "worker-a", "fold-2", {"score": 0.3},
        now_utc=NOW + timedelta(seconds=1),
    )

    import sqlite3
    with sqlite3.connect(queue.database) as db:
        db.execute("DROP TRIGGER research_job_checkpoints_no_delete")
        db.execute(
            "DELETE FROM research_job_checkpoints WHERE job_id=? AND sequence=2",
            ("job-1",),
        )

    with pytest.raises(ValueError, match="does not match its audit events"):
        queue.list_checkpoints("job-1")


def test_latest_checkpoint_validates_deleted_tail_against_audit_history(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    queue.save_checkpoint("job-1", "worker-a", "fold-1", {"score": 0.2}, now_utc=NOW)

    import sqlite3
    with sqlite3.connect(queue.database) as db:
        db.execute("DROP TRIGGER research_job_checkpoints_no_delete")
        db.execute("DELETE FROM research_job_checkpoints WHERE job_id=?", ("job-1",))

    with pytest.raises(ValueError, match="does not match its audit events"):
        queue.get_latest_checkpoint("job-1")


def test_legacy_checkpoint_hash_migration_restores_immutability_guards(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    saved = queue.save_checkpoint(
        "job-1", "worker-a", "fold-1", {"score": 0.2}, now_utc=NOW
    )

    import hashlib
    import sqlite3
    with sqlite3.connect(queue.database) as db:
        db.execute("DROP TRIGGER research_job_checkpoints_no_update")
        db.execute(
            "UPDATE research_job_checkpoints SET fingerprint=? WHERE checkpoint_id=?",
            (
                "sha256:" + hashlib.sha256(b'{"score":0.2}').hexdigest(),
                saved["checkpoint_id"],
            ),
        )

    reopened = ResearchJobQueue(queue.database)
    migrated = reopened.get_latest_checkpoint("job-1")
    assert migrated["fingerprint"] != "sha256:" + hashlib.sha256(
        b'{"score":0.2}'
    ).hexdigest()
    with sqlite3.connect(queue.database) as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute(
                "UPDATE research_job_checkpoints SET checkpoint_key=? WHERE checkpoint_id=?",
                ("mutated", saved["checkpoint_id"]),
            )


def test_research_job_audit_events_reject_direct_update_and_delete(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    event = queue.list_events("job-1")[0]

    import sqlite3
    with sqlite3.connect(queue.database) as db:
        with pytest.raises(sqlite3.IntegrityError, match="audit events are immutable"):
            db.execute(
                "UPDATE research_job_events SET event_type=? WHERE event_id=?",
                ("rewritten", event["event_id"]),
            )
        with pytest.raises(sqlite3.IntegrityError, match="audit events are immutable"):
            db.execute(
                "DELETE FROM research_job_events WHERE event_id=?",
                (event["event_id"],),
            )


def test_checkpoint_history_detects_audit_metadata_tampering(tmp_path):
    queue = make_queue(tmp_path)
    queue.enqueue("job-1", "key-1", {}, scheduled_at_utc=NOW, now_utc=NOW)
    queue.claim_next("worker-a", now_utc=NOW)
    queue.save_checkpoint(
        "job-1", "worker-a", "fold-1", {"score": 0.2}, now_utc=NOW
    )

    import sqlite3
    with sqlite3.connect(queue.database) as db:
        db.execute("DROP TRIGGER research_job_events_no_update")
        db.execute(
            "UPDATE research_job_events SET details_json=? "
            "WHERE job_id=? AND event_type='checkpoint_saved'",
            ('{"checkpoint_key":"rewritten","sequence":1,"fingerprint":"sha256:forged"}', "job-1"),
        )

    with pytest.raises(ValueError, match="metadata does not match its audit event"):
        queue.list_checkpoints("job-1")
    with pytest.raises(ValueError, match="metadata does not match its audit event"):
        queue.get_latest_checkpoint("job-1")

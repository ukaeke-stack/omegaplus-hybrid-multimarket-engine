from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal

UTC = timezone.utc
NOW = datetime(2026, 12, 14, tzinfo=UTC)


def test_journal_reopens_and_recovers_append_only_round_checkpoints(tmp_path):
    path = tmp_path / "cycles.sqlite3"
    journal = ResearchCycleJournal(path)
    journal.create_or_get_cycle("cycle-a", {"dataset": "sha256:abc"}, now_utc=NOW)
    journal.acquire_lease("cycle-a", "worker-1", now_utc=NOW)
    checkpoint = {"candidate_ids": ["candidate-1"], "result": {"samples": 80}}
    first = journal.append_round("cycle-a", 1, checkpoint, owner_id="worker-1", now_utc=NOW)
    assert first["checkpoint"] == checkpoint

    reopened = ResearchCycleJournal(path)
    assert reopened.get_cycle("cycle-a")["status"] == "running"
    assert reopened.list_rounds("cycle-a")[0]["checkpoint"] == checkpoint


def test_manifest_is_immutable(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "cycles.sqlite3")
    journal.create_or_get_cycle("cycle-a", {"dataset": "one"}, now_utc=NOW)
    with pytest.raises(ValueError, match="manifest is immutable"):
        journal.create_or_get_cycle("cycle-a", {"dataset": "two"}, now_utc=NOW)


def test_lease_blocks_competing_worker_and_expiry_allows_reclaim(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "cycles.sqlite3")
    journal.create_or_get_cycle("cycle-a", {}, now_utc=NOW)
    journal.acquire_lease("cycle-a", "worker-1", now_utc=NOW, lease_seconds=30)
    with pytest.raises(RuntimeError, match="held by another worker"):
        journal.acquire_lease("cycle-a", "worker-2", now_utc=NOW + timedelta(seconds=10))
    reclaimed = journal.acquire_lease(
        "cycle-a", "worker-2", now_utc=NOW + timedelta(seconds=31), lease_seconds=30
    )
    assert reclaimed["lease_owner"] == "worker-2"


def test_rounds_are_sequential_idempotent_and_immutable(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "cycles.sqlite3")
    journal.create_or_get_cycle("cycle-a", {}, now_utc=NOW)
    journal.acquire_lease("cycle-a", "worker-1", now_utc=NOW)
    data = {"evidence_fingerprint": "sha256:abc"}
    journal.append_round("cycle-a", 1, data, owner_id="worker-1", now_utc=NOW)
    assert journal.append_round(
        "cycle-a", 1, data, owner_id="worker-1", now_utc=NOW
    )["checkpoint"] == data
    with pytest.raises(ValueError, match="append-only"):
        journal.append_round(
            "cycle-a", 1, {"evidence_fingerprint": "sha256:changed"},
            owner_id="worker-1", now_utc=NOW,
        )
    with pytest.raises(ValueError, match="sequentially"):
        journal.append_round("cycle-a", 3, {}, owner_id="worker-1", now_utc=NOW)


def test_only_lease_owner_can_finish_and_terminal_cycle_cannot_restart(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "cycles.sqlite3")
    journal.create_or_get_cycle("cycle-a", {}, now_utc=NOW)
    journal.acquire_lease("cycle-a", "worker-1", now_utc=NOW)
    with pytest.raises(RuntimeError, match="only the lease owner"):
        journal.finish(
            "cycle-a", owner_id="worker-2", status="completed",
            stop_reason="done", now_utc=NOW,
        )
    finished = journal.finish(
        "cycle-a", owner_id="worker-1", status="completed",
        stop_reason="max_rounds", now_utc=NOW,
    )
    assert finished["status"] == "completed"
    with pytest.raises(ValueError, match="terminal"):
        journal.acquire_lease("cycle-a", "worker-2", now_utc=NOW)



def test_round_checkpoint_rejects_direct_update_and_delete(tmp_path):
    import sqlite3

    path = tmp_path / "cycles.sqlite3"
    journal = ResearchCycleJournal(path)
    journal.create_or_get_cycle("cycle-a", {}, now_utc=NOW)
    journal.acquire_lease("cycle-a", "worker-1", now_utc=NOW)
    journal.append_round("cycle-a", 1, {"score": 0.2}, owner_id="worker-1", now_utc=NOW)

    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute(
                "UPDATE research_cycle_rounds SET checkpoint_json=? WHERE cycle_id=?",
                ('{"score":0.9}', "cycle-a"),
            )
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("DELETE FROM research_cycle_rounds WHERE cycle_id=?", ("cycle-a",))


def test_round_checkpoint_read_detects_out_of_band_tampering(tmp_path):
    import sqlite3

    path = tmp_path / "cycles.sqlite3"
    journal = ResearchCycleJournal(path)
    journal.create_or_get_cycle("cycle-a", {}, now_utc=NOW)
    journal.acquire_lease("cycle-a", "worker-1", now_utc=NOW)
    journal.append_round("cycle-a", 1, {"score": 0.2}, owner_id="worker-1", now_utc=NOW)

    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER research_cycle_rounds_no_update")
        db.execute(
            "UPDATE research_cycle_rounds SET checkpoint_json=? WHERE cycle_id=?",
            ('{"score":0.9}', "cycle-a"),
        )

    with pytest.raises(ValueError, match="SHA-256 verification failed"):
        journal.get_round("cycle-a", 1)
    with pytest.raises(ValueError, match="SHA-256 verification failed"):
        journal.list_rounds("cycle-a")


def test_expired_cycle_lease_cannot_finish(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "cycles.sqlite3")
    journal.create_or_get_cycle("cycle-a", {}, now_utc=NOW)
    journal.acquire_lease("cycle-a", "worker-1", now_utc=NOW, lease_seconds=10)

    with pytest.raises(RuntimeError, match="live research cycle lease"):
        journal.finish(
            "cycle-a", owner_id="worker-1", status="completed",
            stop_reason="done", now_utc=NOW + timedelta(seconds=10),
        )


def test_live_cycle_lease_can_be_renewed_but_expired_lease_cannot_be_revived(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "renew-cycle.sqlite3")
    journal.create_or_get_cycle("cycle-a", {}, now_utc=NOW)
    journal.acquire_lease("cycle-a", "worker-a", now_utc=NOW, lease_seconds=10)

    renewed = journal.renew_lease(
        "cycle-a", "worker-a", now_utc=NOW + timedelta(seconds=5), lease_seconds=20
    )
    assert renewed["lease_expires_utc"] == (NOW + timedelta(seconds=25)).isoformat()

    with pytest.raises(RuntimeError, match="live research cycle lease"):
        journal.renew_lease(
            "cycle-a", "worker-a", now_utc=NOW + timedelta(seconds=26), lease_seconds=20
        )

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
    with pytest.raises(RuntimeError, match="active lease"):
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


def test_durable_journal_rejects_in_memory_database():
    with pytest.raises(ValueError, match="filesystem database path"):
        ResearchCycleJournal(":memory:")


def test_expired_worker_cannot_finish_or_release_cycle(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "cycles.sqlite3")
    journal.create_or_get_cycle("cycle-expiry", {}, now_utc=NOW)
    journal.acquire_lease("cycle-expiry", "worker-1", now_utc=NOW, lease_seconds=10)
    expired_at = NOW + timedelta(seconds=11)
    with pytest.raises(RuntimeError, match="active lease"):
        journal.finish(
            "cycle-expiry", owner_id="worker-1", status="failed",
            stop_reason="late", now_utc=expired_at,
        )
    with pytest.raises(RuntimeError, match="active lease"):
        journal.release_lease("cycle-expiry", owner_id="worker-1", now_utc=expired_at)


def test_checkpoint_rows_are_protected_by_append_only_database_triggers(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "cycles.sqlite3")
    journal.create_or_get_cycle("cycle-immutable", {}, now_utc=NOW)
    journal.acquire_lease("cycle-immutable", "worker-1", now_utc=NOW)
    journal.append_round(
        "cycle-immutable", 1, {"evidence": "sha256:abc"},
        owner_id="worker-1", now_utc=NOW,
    )
    with journal._connect() as db:
        with pytest.raises(Exception, match="append-only"):
            db.execute(
                "UPDATE research_cycle_rounds SET checkpoint_json='{}' WHERE cycle_id='cycle-immutable'"
            )
        with pytest.raises(Exception, match="append-only"):
            db.execute("DELETE FROM research_cycle_rounds WHERE cycle_id='cycle-immutable'")



def test_active_owner_can_renew_lease_and_competing_worker_remains_blocked(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "cycles.sqlite3")
    journal.create_or_get_cycle("cycle-renew", {}, now_utc=NOW)
    initial = journal.acquire_lease("cycle-renew", "worker-1", now_utc=NOW, lease_seconds=10)
    renewed_at = NOW + timedelta(seconds=5)
    renewed = journal.renew_lease(
        "cycle-renew", "worker-1", now_utc=renewed_at, lease_seconds=40
    )
    assert renewed["lease_expires_utc"] == (renewed_at + timedelta(seconds=40)).isoformat()
    assert renewed["lease_expires_utc"] > initial["lease_expires_utc"]
    with pytest.raises(RuntimeError, match="held by another worker"):
        journal.acquire_lease(
            "cycle-renew", "worker-2", now_utc=renewed_at + timedelta(seconds=20)
        )


def test_expired_or_wrong_owner_cannot_renew_lease(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "cycles.sqlite3")
    journal.create_or_get_cycle("cycle-renew-expired", {}, now_utc=NOW)
    journal.acquire_lease(
        "cycle-renew-expired", "worker-1", now_utc=NOW, lease_seconds=10
    )
    with pytest.raises(RuntimeError, match="active, unexpired lease"):
        journal.renew_lease(
            "cycle-renew-expired", "worker-1",
            now_utc=NOW + timedelta(seconds=10), lease_seconds=30,
        )
    with pytest.raises(RuntimeError, match="active, unexpired lease"):
        journal.renew_lease(
            "cycle-renew-expired", "worker-2",
            now_utc=NOW + timedelta(seconds=1), lease_seconds=30,
        )


def test_lease_renewal_rejects_invalid_duration_and_terminal_cycles(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "cycles.sqlite3")
    journal.create_or_get_cycle("cycle-renew-terminal", {}, now_utc=NOW)
    journal.acquire_lease("cycle-renew-terminal", "worker-1", now_utc=NOW)
    for invalid in (0, -1, 3601, True):
        with pytest.raises(ValueError, match="lease_seconds"):
            journal.renew_lease(
                "cycle-renew-terminal", "worker-1",
                now_utc=NOW, lease_seconds=invalid,
            )
    journal.finish(
        "cycle-renew-terminal", owner_id="worker-1", status="completed",
        stop_reason="done", now_utc=NOW,
    )
    with pytest.raises(RuntimeError, match="active, unexpired lease"):
        journal.renew_lease(
            "cycle-renew-terminal", "worker-1",
            now_utc=NOW, lease_seconds=30,
        )

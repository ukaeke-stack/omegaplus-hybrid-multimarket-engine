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

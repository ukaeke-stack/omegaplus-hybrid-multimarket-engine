from datetime import datetime, timedelta, timezone

from omegaplus_engine.strategy.research_cycle_journal import ResearchCycleJournal


NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


def test_cycle_lease_renewal_never_shortens_existing_deadline(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "monotonic-cycle-lease.sqlite3")
    journal.create_or_get_cycle("cycle-1", {}, now_utc=NOW)
    initial = journal.acquire_lease(
        "cycle-1", "worker-a", now_utc=NOW, lease_seconds=30
    )

    # A delayed or clock-shifted renewal may propose an earlier deadline.
    renewed = journal.renew_lease(
        "cycle-1", "worker-a",
        now_utc=NOW + timedelta(seconds=5),
        lease_seconds=2,
    )

    assert renewed["lease_expires_utc"] == initial["lease_expires_utc"]
    assert renewed["updated_at_utc"] == (NOW + timedelta(seconds=5)).isoformat()


def test_cycle_lease_renewal_extends_deadline_when_new_deadline_is_later(tmp_path):
    journal = ResearchCycleJournal(tmp_path / "monotonic-cycle-lease-later.sqlite3")
    journal.create_or_get_cycle("cycle-1", {}, now_utc=NOW)
    journal.acquire_lease("cycle-1", "worker-a", now_utc=NOW, lease_seconds=10)

    renewed = journal.renew_lease(
        "cycle-1", "worker-a",
        now_utc=NOW + timedelta(seconds=5),
        lease_seconds=20,
    )

    assert renewed["lease_expires_utc"] == (NOW + timedelta(seconds=25)).isoformat()

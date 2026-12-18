from datetime import datetime, timezone
import os
import sqlite3
import pytest
from omegaplus_engine.strategy.market_eligibility import MarketEligibilityRegistry
from omegaplus_engine.strategy.safety_incidents import SafetyIncidentJournal

NOW = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)
EVIDENCE = "sha256:" + "a" * 64


def test_unknown_market_is_blocked_by_default():
    registry = MarketEligibilityRegistry()
    state = registry.get_state("over_2_5")
    assert state["state"] == "benchmark_blocked"
    assert state["eligible"] is False
    registry.close()


def test_skipped_benchmark_cannot_be_interpreted_as_approval():
    registry = MarketEligibilityRegistry()
    registry.set_state("over_2_5", "benchmark_blocked",
        reason="MODEL-12 audit skipped: pinned artifact unavailable",
        actor="research-operator", occurred_at_utc=NOW)
    assert registry.get_state("over_2_5")["eligible"] is False
    with pytest.raises(PermissionError, match="verified evidence fingerprint"):
        registry.set_state("over_2_5", "approved", reason="benchmark skipped",
            actor="research-operator", occurred_at_utc=NOW)
    registry.close()


def test_approval_requires_evidence_fingerprint_and_human_actor():
    registry = MarketEligibilityRegistry()
    with pytest.raises(PermissionError, match="cannot approve"):
        registry.set_state("over_2_5", "approved", reason="CI passed",
            actor="benchmark", occurred_at_utc=NOW, evidence_fingerprint=EVIDENCE)
    registry.set_state("over_2_5", "awaiting_human_approval",
        reason="evidence package ready for review", actor="research-operator",
        occurred_at_utc=NOW, evidence_fingerprint=EVIDENCE)
    registry.set_state("over_2_5", "approved", reason="human review completed",
        actor="named-reviewer", occurred_at_utc=NOW, evidence_fingerprint=EVIDENCE)
    assert registry.get_state("over_2_5")["eligible"] is True
    registry.close()


def test_suspension_revokes_eligibility_without_erasing_history():
    registry = MarketEligibilityRegistry()
    registry.set_state("over_2_5", "awaiting_human_approval",
        reason="evidence ready for review", actor="research-operator",
        occurred_at_utc=NOW, evidence_fingerprint=EVIDENCE)
    registry.set_state("over_2_5", "approved", reason="reviewed evidence",
        actor="named-reviewer", occurred_at_utc=NOW.replace(minute=1),
        evidence_fingerprint=EVIDENCE)
    registry.set_state("over_2_5", "suspended", reason="evidence integrity alert",
        actor="safety-operator", occurred_at_utc=NOW.replace(hour=9))
    assert registry.get_state("over_2_5")["eligible"] is False
    assert [e["state"] for e in registry.list_events("over_2_5")] == [
        "awaiting_human_approval", "approved", "suspended"
    ]
    registry.close()


def test_events_are_append_only_and_fingerprints_are_validated():
    registry = MarketEligibilityRegistry()
    event = registry.set_state("btts", "validation_pending", reason="not complete",
        actor="research-operator", occurred_at_utc=NOW)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._db.execute("DELETE FROM market_eligibility_events")
    with pytest.raises(ValueError, match="SHA-256"):
        registry.set_state("btts", "approved", reason="invalid evidence",
            actor="named-reviewer", occurred_at_utc=NOW, evidence_fingerprint="bad")
    assert registry.get_state("btts")["event_id"] == event["event_id"]
    registry.close()


def test_naive_timestamps_and_unaccountable_actors_are_rejected():
    registry = MarketEligibilityRegistry()
    with pytest.raises(ValueError, match="timezone-aware"):
        registry.set_state("btts", "validation_pending", reason="pending",
            actor="research-operator", occurred_at_utc=datetime(2026, 12, 16))
    with pytest.raises(ValueError, match="accountable actor"):
        registry.set_state("btts", "validation_pending", reason="pending",
            actor="anonymous", occurred_at_utc=NOW)
    registry.close()


def test_approval_cannot_skip_human_review_queue_state():
    registry = MarketEligibilityRegistry()
    with pytest.raises(PermissionError, match="prior awaiting_human_approval"):
        registry.set_state("over_2_5", "approved", reason="skip review",
            actor="named-reviewer", occurred_at_utc=NOW, evidence_fingerprint=EVIDENCE)
    assert registry.get_state("over_2_5")["eligible"] is False
    registry.close()


def test_approval_must_bind_the_same_evidence_that_was_reviewed():
    registry = MarketEligibilityRegistry()
    registry.set_state("over_2_5", "awaiting_human_approval",
        reason="package A sent for review", actor="research-operator",
        occurred_at_utc=NOW, evidence_fingerprint=EVIDENCE)
    with pytest.raises(PermissionError, match="must match the reviewed evidence"):
        registry.set_state("over_2_5", "approved", reason="approve different package",
            actor="named-reviewer", occurred_at_utc=NOW.replace(minute=1),
            evidence_fingerprint="sha256:" + "b" * 64)
    assert registry.get_state("over_2_5")["eligible"] is False
    registry.close()


def test_promotion_guard_serializes_suspension_across_registry_connections(tmp_path):
    import threading

    database = str(tmp_path / "eligibility.sqlite")
    promoting = MarketEligibilityRegistry(database)
    suspending = MarketEligibilityRegistry(database)
    promoting.set_state("over_2_5", "awaiting_human_approval",
        reason="review package ready", actor="research-operator",
        occurred_at_utc=NOW, evidence_fingerprint=EVIDENCE)
    promoting.set_state("over_2_5", "approved", reason="reviewed",
        actor="named-reviewer", occurred_at_utc=NOW.replace(minute=1),
        evidence_fingerprint=EVIDENCE)

    attempting = threading.Event()
    finished = threading.Event()
    errors = []

    def suspend():
        attempting.set()
        try:
            suspending.set_state("over_2_5", "suspended",
                reason="concurrent integrity alert", actor="safety-operator",
                occurred_at_utc=NOW.replace(minute=2))
        except Exception as exc:
            errors.append(exc)
        finally:
            finished.set()

    worker = threading.Thread(target=suspend)
    with promoting.promotion_guard("over_2_5", EVIDENCE):
        worker.start()
        assert attempting.wait(timeout=1)
        assert not finished.wait(timeout=0.1)

    worker.join(timeout=2)
    assert not worker.is_alive()
    assert not errors
    assert finished.is_set()
    assert promoting.get_state("over_2_5")["state"] == "suspended"
    promoting.close()
    suspending.close()


def test_promotion_guard_rejects_unapproved_or_mismatched_evidence():
    registry = MarketEligibilityRegistry()
    with pytest.raises(PermissionError, match="not approved"):
        with registry.promotion_guard("over_2_5", EVIDENCE):
            pass
    registry.set_state("over_2_5", "awaiting_human_approval",
        reason="package A", actor="research-operator",
        occurred_at_utc=NOW, evidence_fingerprint=EVIDENCE)
    registry.set_state("over_2_5", "approved", reason="package A reviewed",
        actor="named-reviewer", occurred_at_utc=NOW.replace(minute=1),
        evidence_fingerprint=EVIDENCE)
    with pytest.raises(PermissionError, match="does not bind"):
        with registry.promotion_guard("over_2_5", "sha256:" + "b" * 64):
            pass
    registry.close()



def test_forecast_guard_serializes_suspension_across_registry_connections(tmp_path):
    import threading

    database = str(tmp_path / "forecast-eligibility.sqlite")
    forecasting = MarketEligibilityRegistry(database)
    suspending = MarketEligibilityRegistry(database)
    forecasting.set_state("over_2_5", "awaiting_human_approval",
        reason="review package ready", actor="research-operator",
        occurred_at_utc=NOW, evidence_fingerprint=EVIDENCE)
    forecasting.set_state("over_2_5", "approved", reason="reviewed",
        actor="named-reviewer", occurred_at_utc=NOW.replace(minute=1),
        evidence_fingerprint=EVIDENCE)

    attempting = threading.Event()
    finished = threading.Event()
    errors = []

    def suspend():
        attempting.set()
        try:
            suspending.set_state("over_2_5", "suspended",
                reason="concurrent integrity alert", actor="safety-operator",
                occurred_at_utc=NOW.replace(minute=2))
        except Exception as exc:
            errors.append(exc)
        finally:
            finished.set()

    worker = threading.Thread(target=suspend)
    with forecasting.forecast_guard("over_2_5"):
        worker.start()
        assert attempting.wait(timeout=1)
        assert not finished.wait(timeout=0.1)

    worker.join(timeout=2)
    assert not worker.is_alive()
    assert not errors
    assert finished.is_set()
    assert forecasting.get_state("over_2_5")["state"] == "suspended"
    forecasting.close()
    suspending.close()


def test_forecast_guard_fails_closed_for_unapproved_market():
    registry = MarketEligibilityRegistry()
    with pytest.raises(PermissionError, match="not approved for forecasting"):
        with registry.forecast_guard("over_2_5"):
            pass
    registry.close()


def test_exact_duplicate_event_retry_is_idempotent():
    registry = MarketEligibilityRegistry()
    first = registry.set_state(
        "over_2_5", "validation_pending", reason="same event retry",
        actor="research-operator", occurred_at_utc=NOW,
    )
    retried = registry.set_state(
        "over_2_5", "validation_pending", reason="same event retry",
        actor="research-operator", occurred_at_utc=NOW,
    )
    assert retried == first
    assert len(registry.list_events("over_2_5")) == 1
    registry.close()


def test_registry_reopens_with_committed_history_and_discards_uncommitted_write(tmp_path):
    database = str(tmp_path / "eligibility-crash-recovery.sqlite")
    registry = MarketEligibilityRegistry(database)
    committed = registry.set_state(
        "over_2_5", "validation_pending", reason="durable event",
        actor="research-operator", occurred_at_utc=NOW,
    )

    # Simulate process interruption after a write begins but before commit.
    registry._db.execute("BEGIN IMMEDIATE")
    registry._db.execute(
        "INSERT INTO market_eligibility_events "
        "(event_id, market_id, state, reason, evidence_fingerprint, actor, occurred_at_utc) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        ("interrupted-event", "btts", "validation_pending", "uncommitted",
         None, "research-operator", NOW.isoformat().replace("+00:00", "Z")),
    )
    registry.close()

    reopened = MarketEligibilityRegistry(database)
    assert reopened.get_state("over_2_5")["event_id"] == committed["event_id"]
    assert reopened.get_state("btts")["state"] == "benchmark_blocked"
    assert reopened.list_events("over_2_5") == [committed]
    reopened.close()


def test_sqlite_lock_timeout_fails_closed_then_exact_retry_commits(tmp_path):
    database = str(tmp_path / "eligibility-lock-timeout.sqlite")
    registry = MarketEligibilityRegistry(database, lock_timeout_seconds=0.05)
    blocker = sqlite3.connect(database, timeout=0, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")

    with pytest.raises(sqlite3.OperationalError, match="locked"):
        registry.set_state(
            "over_2_5", "suspended", reason="integrity alert",
            actor="safety-operator", occurred_at_utc=NOW,
        )

    # The failed BEGIN/commit attempt must not create or expose a partial event.
    assert registry.get_state("over_2_5")["state"] == "benchmark_blocked"
    assert registry.list_events("over_2_5") == []

    blocker.execute("ROLLBACK")
    committed = registry.set_state(
        "over_2_5", "suspended", reason="integrity alert",
        actor="safety-operator", occurred_at_utc=NOW,
    )
    retried = registry.set_state(
        "over_2_5", "suspended", reason="integrity alert",
        actor="safety-operator", occurred_at_utc=NOW,
    )
    assert retried == committed
    assert len(registry.list_events("over_2_5")) == 1
    assert registry.get_state("over_2_5")["state"] == "suspended"

    blocker.close()
    registry.close()


def test_bounded_state_retry_succeeds_after_transient_lock_is_released(tmp_path):
    import threading
    import time

    database = str(tmp_path / "eligibility-bounded-retry.sqlite")
    registry = MarketEligibilityRegistry(database, lock_timeout_seconds=0.01)
    blocker = sqlite3.connect(database, timeout=0, isolation_level=None, check_same_thread=False)
    blocker.execute("BEGIN IMMEDIATE")

    def release_lock():
        time.sleep(0.06)
        blocker.execute("ROLLBACK")

    worker = threading.Thread(target=release_lock)
    worker.start()
    event = registry.set_state_with_retry(
        "over_2_5", "suspended", reason="integrity alert",
        actor="safety-operator", occurred_at_utc=NOW,
        max_attempts=5, initial_backoff_seconds=0.02,
        max_backoff_seconds=0.04,
    )
    worker.join(timeout=1)
    assert not worker.is_alive()
    assert registry.get_state("over_2_5")["event_id"] == event["event_id"]
    assert len(registry.list_events("over_2_5")) == 1
    blocker.close()
    registry.close()


def test_bounded_state_retry_exhaustion_is_not_a_confirmed_suspension(tmp_path):
    database = str(tmp_path / "eligibility-bounded-retry-exhausted.sqlite")
    registry = MarketEligibilityRegistry(database, lock_timeout_seconds=0.01)
    blocker = sqlite3.connect(database, timeout=0, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")
    with pytest.raises(sqlite3.OperationalError, match="locked"):
        registry.set_state_with_retry(
            "over_2_5", "suspended", reason="integrity alert",
            actor="safety-operator", occurred_at_utc=NOW,
            max_attempts=2, initial_backoff_seconds=0,
            max_backoff_seconds=0,
        )
    assert registry.get_state("over_2_5")["state"] == "benchmark_blocked"
    assert registry.list_events("over_2_5") == []
    blocker.execute("ROLLBACK")
    blocker.close()
    registry.close()


@pytest.mark.parametrize("timeout", [-0.1, float("inf"), float("nan"), True, "1"])
def test_sqlite_lock_timeout_rejects_invalid_configuration(timeout):
    with pytest.raises(ValueError, match="finite non-negative"):
        MarketEligibilityRegistry(lock_timeout_seconds=timeout)


def test_bounded_state_retry_does_not_retry_non_lock_operational_errors(monkeypatch):
    registry = MarketEligibilityRegistry()
    calls = []

    def fail_with_io_error(*args, **kwargs):
        calls.append((args, kwargs))
        raise sqlite3.OperationalError("disk I/O error")

    monkeypatch.setattr(registry, "set_state", fail_with_io_error)
    with pytest.raises(sqlite3.OperationalError, match="disk I/O error"):
        registry.set_state_with_retry(
            "over_2_5", "suspended", reason="integrity alert",
            actor="safety-operator", occurred_at_utc=NOW,
            max_attempts=5, initial_backoff_seconds=0,
            max_backoff_seconds=0,
        )
    assert len(calls) == 1
    registry.close()


def test_bounded_state_retry_stops_after_configured_attempt_count(monkeypatch):
    registry = MarketEligibilityRegistry()
    attempts = []

    def always_locked(*args, **kwargs):
        attempts.append(1)
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(registry, "set_state", always_locked)
    with pytest.raises(sqlite3.OperationalError, match="database is locked"):
        registry.set_state_with_retry(
            "over_2_5", "suspended", reason="integrity alert",
            actor="safety-operator", occurred_at_utc=NOW,
            max_attempts=4, initial_backoff_seconds=0,
            max_backoff_seconds=0,
        )
    assert len(attempts) == 4
    registry.close()



def test_retry_exhaustion_records_unconfirmed_suspension_in_separate_journal(tmp_path):
    database = str(tmp_path / "eligibility.sqlite")
    registry = MarketEligibilityRegistry(database, lock_timeout_seconds=0.01)
    journal = SafetyIncidentJournal(str(tmp_path / "safety-incidents.sqlite"))
    blocker = sqlite3.connect(database, timeout=0, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")

    with pytest.raises(sqlite3.OperationalError, match="locked"):
        registry.set_state_with_retry(
            "over_2_5", "suspended", reason="integrity alert",
            actor="safety-operator", occurred_at_utc=NOW,
            max_attempts=2, initial_backoff_seconds=0,
            max_backoff_seconds=0, incident_journal=journal,
        )

    incidents = journal.list_unresolved()
    assert len(incidents) == 1
    assert incidents[0]["market_id"] == "over_2_5"
    assert incidents[0]["requested_state"] == "suspended"
    assert incidents[0]["attempt_count"] == 2
    assert incidents[0]["source_database"] == database
    assert registry.get_state("over_2_5")["state"] == "benchmark_blocked"

    blocker.execute("ROLLBACK")
    blocker.close()
    journal.close()
    registry.close()



def test_unconfirmed_incident_journal_must_not_share_locked_eligibility_database(tmp_path):
    database = str(tmp_path / "shared.sqlite")
    registry = MarketEligibilityRegistry(database, lock_timeout_seconds=0.01)
    journal = SafetyIncidentJournal(database)
    blocker = sqlite3.connect(database, timeout=0, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")

    with pytest.raises(sqlite3.OperationalError, match="locked") as captured:
        registry.set_state_with_retry(
            "over_2_5", "suspended", reason="integrity alert",
            actor="safety-operator", occurred_at_utc=NOW,
            max_attempts=1, initial_backoff_seconds=0,
            max_backoff_seconds=0, incident_journal=journal,
        )

    assert any("separate database file" in note for note in getattr(captured.value, "__notes__", []))
    assert journal.list_unresolved() == []
    blocker.execute("ROLLBACK")
    blocker.close()
    journal.close()
    registry.close()


def test_incident_journal_symlink_cannot_bypass_database_separation_guard(tmp_path):
    database = str(tmp_path / "eligibility.sqlite")
    alias = str(tmp_path / "eligibility-alias.sqlite")
    registry = MarketEligibilityRegistry(database, lock_timeout_seconds=0.01)
    os.symlink(database, alias)
    journal = SafetyIncidentJournal(alias)
    blocker = sqlite3.connect(database, timeout=0, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")

    with pytest.raises(sqlite3.OperationalError, match="locked") as captured:
        registry.set_state_with_retry(
            "over_2_5", "suspended", reason="integrity alert",
            actor="safety-operator", occurred_at_utc=NOW,
            max_attempts=1, initial_backoff_seconds=0,
            max_backoff_seconds=0, incident_journal=journal,
        )

    assert any("separate database file" in note for note in getattr(captured.value, "__notes__", []))
    assert journal.list_unresolved() == []
    blocker.execute("ROLLBACK")
    blocker.close()
    journal.close()
    registry.close()


def test_incident_journal_hardlink_cannot_bypass_database_separation_guard(tmp_path):
    database = str(tmp_path / "eligibility.sqlite")
    alias = str(tmp_path / "eligibility-hardlink.sqlite")
    registry = MarketEligibilityRegistry(database, lock_timeout_seconds=0.01)
    os.link(database, alias)

    class JournalAlias:
        # Do not open the same SQLite inode through a second pathname: SQLite
        # WAL sidecars are path-based and hard-linked database aliases are not
        # a supported multi-connection deployment pattern.
        database = alias

    blocker = sqlite3.connect(database, timeout=0, isolation_level=None)
    blocker.execute("BEGIN IMMEDIATE")

    with pytest.raises(sqlite3.OperationalError, match="locked") as captured:
        registry.set_state_with_retry(
            "over_2_5", "suspended", reason="integrity alert",
            actor="safety-operator", occurred_at_utc=NOW,
            max_attempts=1, initial_backoff_seconds=0,
            max_backoff_seconds=0, incident_journal=JournalAlias(),
        )

    assert any("separate database file" in note for note in getattr(captured.value, "__notes__", []))
    blocker.execute("ROLLBACK")
    blocker.close()
    registry.close()

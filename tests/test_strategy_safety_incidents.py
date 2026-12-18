from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.strategy.safety_incidents import SafetyIncidentJournal

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)


def _record(journal):
    return journal.record_unconfirmed(
        market_id="over_2_5",
        requested_state="suspended",
        reason="integrity alert; state write exhausted retries",
        actor="safety-operator",
        source_database="/var/lib/omegaplus/eligibility.sqlite",
        error=sqlite3.OperationalError("database is locked"),
        attempt_count=3,
        occurred_at_utc=NOW,
    )


def test_journal_requires_separate_durable_database(tmp_path):
    with pytest.raises(ValueError, match="separate durable"):
        SafetyIncidentJournal(":memory:")
    journal = SafetyIncidentJournal(str(tmp_path / "incidents.sqlite"))
    journal.close()


def test_failed_state_change_is_recorded_as_unconfirmed_and_visible(tmp_path):
    journal = SafetyIncidentJournal(str(tmp_path / "incidents.sqlite"))
    event = _record(journal)

    assert event["status"] == "unconfirmed"
    assert event["requested_state"] == "suspended"
    assert event["error_type"] == "OperationalError"
    assert event["attempt_count"] == 3
    assert len(journal.list_unresolved()) == 1
    assert journal.get_incident(event["incident_id"])["status"] == "unresolved"
    journal.close()


def test_exact_incident_retry_is_idempotent(tmp_path):
    journal = SafetyIncidentJournal(str(tmp_path / "incidents.sqlite"))
    first = _record(journal)
    second = _record(journal)

    assert first["incident_id"] == second["incident_id"]
    assert second["status"] == "unconfirmed"
    assert len(journal.get_incident(first["incident_id"])["events"]) == 1
    journal.close()


def test_resolution_appends_event_without_erasing_original_incident(tmp_path):
    journal = SafetyIncidentJournal(str(tmp_path / "incidents.sqlite"))
    opened = _record(journal)
    resolved = journal.resolve(
        opened["incident_id"],
        actor="incident-reviewer",
        resolution="Registry suspension retried and confirmed separately.",
        occurred_at_utc=NOW.replace(minute=5),
    )

    incident = journal.get_incident(opened["incident_id"])
    assert resolved["status"] == "resolved"
    assert incident["status"] == "resolved"
    assert [event["event_type"] for event in incident["events"]] == [
        "state_change_unconfirmed", "operator_resolved"
    ]
    assert journal.list_unresolved() == []
    journal.close()


def test_resolution_retry_is_idempotent_and_conflicting_resolution_is_rejected(tmp_path):
    journal = SafetyIncidentJournal(str(tmp_path / "incidents.sqlite"))
    opened = _record(journal)
    args = {
        "actor": "incident-reviewer",
        "resolution": "Reviewed and closed.",
        "occurred_at_utc": NOW.replace(minute=5),
    }
    first = journal.resolve(opened["incident_id"], **args)
    retry = journal.resolve(opened["incident_id"], **args)

    assert first["event_id"] == retry["event_id"]
    assert retry["status"] == "resolved"
    with pytest.raises(PermissionError, match="already resolved"):
        journal.resolve(
            opened["incident_id"], actor="another-reviewer",
            resolution="Different closure.", occurred_at_utc=NOW.replace(minute=6),
        )
    journal.close()


def test_unknown_incident_cannot_be_resolved(tmp_path):
    journal = SafetyIncidentJournal(str(tmp_path / "incidents.sqlite"))
    with pytest.raises(LookupError, match="unknown safety incident"):
        journal.resolve(
            "missing", actor="incident-reviewer", resolution="closed",
            occurred_at_utc=NOW,
        )
    journal.close()


def test_incident_events_are_append_only(tmp_path):
    journal = SafetyIncidentJournal(str(tmp_path / "incidents.sqlite"))
    event = _record(journal)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        journal._db.execute(
            "DELETE FROM safety_incident_events WHERE incident_id = ?",
            (event["incident_id"],),
        )
    journal.close()


def test_invalid_incident_inputs_are_rejected(tmp_path):
    journal = SafetyIncidentJournal(str(tmp_path / "incidents.sqlite"))
    with pytest.raises(ValueError, match="timezone-aware"):
        journal.record_unconfirmed(
            market_id="over_2_5", requested_state="suspended", reason="alert",
            actor="safety-operator", source_database="eligibility.sqlite",
            error=RuntimeError("failed"), attempt_count=1,
            occurred_at_utc=datetime(2026, 12, 18),
        )
    with pytest.raises(ValueError, match="positive integer"):
        journal.record_unconfirmed(
            market_id="over_2_5", requested_state="suspended", reason="alert",
            actor="safety-operator", source_database="eligibility.sqlite",
            error=RuntimeError("failed"), attempt_count=0, occurred_at_utc=NOW,
        )
    journal.close()

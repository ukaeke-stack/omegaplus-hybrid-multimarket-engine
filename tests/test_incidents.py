from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import sqlite3
import pytest

from omegaplus_engine.operations.incidents import IncidentEvent, IncidentEventStore

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)
SCOPE = {"sport_id": "football", "provider_id": "provider-a"}

def event(event_id="evt-1", incident_id="inc-1", event_type="opened", **overrides):
    values = {
        "event_id": event_id, "incident_id": incident_id, "event_type": event_type,
        "severity": "high", "category": "provider", "source": "provider-a-monitor",
        "scope": SCOPE, "actor": "ops:operator-1", "summary": "Provider request failures observed",
        "occurred_at_utc": NOW, "evidence_refs": ("poll-attempt:1",),
    }
    values.update(overrides)
    return IncidentEvent(**values)

def test_lifecycle_is_append_only_and_readable():
    store = IncidentEventStore()
    assert store.append(event()) == 1
    assert store.append(event("evt-2", event_type="acknowledged", summary="Incident acknowledged")) == 2
    assert store.append(event("evt-3", event_type="mitigated", summary="Traffic shifted", evidence_refs=("change:42",))) == 3
    assert store.append(event("evt-4", event_type="resolved", summary="Provider errors returned to baseline", evidence_refs=("poll-window:7",))) == 4
    incident = store.get_incident("inc-1")
    assert incident["status"] == "resolved"
    assert incident["event_count"] == 4
    assert [item["sequence"] for item in incident["events"]] == [1, 2, 3, 4]
    store.close()

def test_resolved_incident_can_only_reopen_with_evidence():
    store = IncidentEventStore()
    store.append(event())
    store.append(event("evt-2", event_type="resolved"))
    assert store.append(event("evt-3", event_type="reopened", evidence_refs=("new-alert:9",))) == 3
    assert store.get_incident("inc-1")["status"] == "open"
    store.close()

@pytest.mark.parametrize("current,next_type", [
    ("open", "opened"), ("open", "reopened"), ("acknowledged", "opened"),
    ("mitigated", "opened"), ("resolved", "acknowledged"),
])
def test_invalid_transitions_are_rejected(current, next_type):
    store = IncidentEventStore()
    store.append(event())
    if current != "open":
        store.append(event("evt-2", event_type=current))
    with pytest.raises(ValueError, match="invalid incident transition"):
        store.append(event("evt-next", event_type=next_type))
    store.close()

def test_first_event_must_open_incident():
    store = IncidentEventStore()
    with pytest.raises(ValueError, match="first event"):
        store.append(event(event_type="acknowledged"))
    store.close()

def test_exact_event_replay_is_idempotent_and_conflict_fails():
    store = IncidentEventStore()
    original = event()
    assert store.append(original) == 1
    assert store.append(original) == 1
    with pytest.raises(ValueError, match="conflicting evidence"):
        store.append(event(summary="Different event under same identifier"))
    assert store.get_incident("inc-1")["event_count"] == 1
    store.close()

def test_incident_scope_source_and_category_are_immutable():
    store = IncidentEventStore()
    store.append(event())
    with pytest.raises(ValueError, match="must remain constant"):
        store.append(event("evt-2", event_type="acknowledged", scope={"sport_id": "basketball"}))
    with pytest.raises(ValueError, match="must remain constant"):
        store.append(event("evt-3", event_type="acknowledged", source="provider-b-monitor"))
    store.close()

def test_evidence_required_for_mitigation_resolution_and_reopen():
    with pytest.raises(ValueError, match="requires evidence_refs"):
        event(event_type="resolved", evidence_refs=())
    with pytest.raises(ValueError, match="requires evidence_refs"):
        event(event_type="mitigated", evidence_refs=())
    with pytest.raises(ValueError, match="requires evidence_refs"):
        event(event_type="reopened", evidence_refs=())

def test_validation_rejects_bad_scope_severity_timestamp_and_summary():
    with pytest.raises(ValueError, match="unsupported incident severity"):
        event(severity="urgent")
    with pytest.raises(ValueError, match="non-empty mapping"):
        event(scope={})
    with pytest.raises(ValueError, match="timezone-aware"):
        event(occurred_at_utc=datetime(2026, 12, 24, 9))
    with pytest.raises(ValueError, match="1000-character"):
        event(summary="x" * 1001)

def test_scope_is_snapshotted():
    scope = dict(SCOPE)
    item = event(scope=scope)
    scope["provider_id"] = "mutated"
    assert item.scope["provider_id"] == "provider-a"

def test_list_filters_and_pagination():
    store = IncidentEventStore()
    store.append(event())
    store.append(event("evt-2", incident_id="inc-2", severity="low", category="worker", source="worker-watch"))
    page = store.list_incidents(severity="high", limit=1, offset=0)
    assert page["total"] == 1
    assert page["items"][0]["incident_id"] == "inc-1"
    assert store.list_incidents(status="open")["total"] == 2
    store.close()

def test_persistence_across_reopen(tmp_path):
    path = tmp_path / "incidents.sqlite"
    first = IncidentEventStore(path)
    first.append(event())
    first.close()
    second = IncidentEventStore(path)
    assert second.get_incident("inc-1")["status"] == "open"
    second.close()

def test_database_rejects_update_and_delete():
    store = IncidentEventStore()
    store.append(event())
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("UPDATE incident_events SET summary='tampered'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("DELETE FROM incident_events")
    store.close()

def test_read_only_mode_does_not_create_missing_database(tmp_path):
    missing = tmp_path / "missing.sqlite"
    with pytest.raises(FileNotFoundError):
        IncidentEventStore(missing, read_only=True)
    assert not missing.exists()

def test_read_only_mode_rejects_writes(tmp_path):
    path = tmp_path / "incidents.sqlite"
    store = IncidentEventStore(path)
    store.append(event())
    store.close()
    readonly = IncidentEventStore(path, read_only=True)
    with pytest.raises(sqlite3.OperationalError):
        readonly.append(event("evt-2", event_type="acknowledged"))
    assert readonly.get_incident("inc-1")["event_count"] == 1
    readonly.close()

def test_concurrent_duplicate_delivery_is_idempotent(tmp_path):
    path = tmp_path / "concurrent.sqlite"
    setup = IncidentEventStore(path)
    setup.close()
    def append_same():
        connection = IncidentEventStore(path)
        try:
            return connection.append(event())
        finally:
            connection.close()
    with ThreadPoolExecutor(max_workers=4) as pool:
        assert list(pool.map(lambda _: append_same(), range(8))) == [1] * 8
    check = IncidentEventStore(path)
    assert check.get_incident("inc-1")["event_count"] == 1
    check.close()

 
def test_identity_and_scope_payloads_are_bounded():
    with pytest.raises(ValueError, match="256-character"):
        event(actor="a" * 257)
    with pytest.raises(ValueError, match="20-field"):
        event(scope={f"key-{i}": "value" for i in range(21)})
    with pytest.raises(ValueError, match="bounded non-empty strings"):
        event(scope={"provider_id": "x" * 257})
    with pytest.raises(ValueError, match="control characters"):
        event(source="provider\nmonitor")
    with pytest.raises(ValueError, match="control characters"):
        event(evidence_refs=("poll\n1",))

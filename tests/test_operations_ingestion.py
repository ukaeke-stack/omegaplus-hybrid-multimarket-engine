from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.operations.ingestion import IngestionEventStore, IngestionRunEvent


NOW = datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc)
SCOPE = {"sport_id": "football", "provider_id": "provider-a", "competition_id": "eng:premier-league"}


def event(event_id, event_type="started", *, run_id="run-1", at=NOW, **kwargs):
    return IngestionRunEvent(
        event_id=event_id, run_id=run_id, event_type=event_type,
        source="api-football-fixtures", scope=SCOPE, occurred_at_utc=at, **kwargs,
    )


def test_ingestion_run_is_durable_append_only_and_readable_after_restart(tmp_path):
    path = tmp_path / "ingestion.sqlite"
    store = IngestionEventStore(path)
    assert store.append(event("evt-1")) == 1
    store.append(event(
        "evt-2", "progress", at=NOW + timedelta(seconds=10),
        records_received=20, records_parsed=18, records_accepted=15,
        records_rejected=2, records_quarantined=1,
        source_reference="provider-response:batch-17",
        payload_sha256="a" * 64,
    ))
    store.append(event(
        "evt-3", "completed", at=NOW + timedelta(seconds=20),
        records_received=20, records_parsed=18, records_accepted=15,
        records_rejected=2, records_quarantined=1,
    ))
    store.close()

    reopened = IngestionEventStore(path)
    run = reopened.get_run("run-1")
    assert run["status"] == "completed"
    assert run["event_count"] == 3
    assert run["counters"]["records_accepted"] == 15
    assert run["events"][1]["payload_sha256"] == "a" * 64
    assert run["interpretation"] == (
        "persisted_ingestion_events_not_worker_health_or_prediction_readiness"
    )
    reopened.close()


def test_event_id_replay_is_idempotent_but_conflicting_replay_fails(tmp_path):
    store = IngestionEventStore(tmp_path / "events.sqlite")
    original = event("evt-1")
    assert store.append(original) == 1
    assert store.append(original) == 1
    with pytest.raises(ValueError, match="conflicting evidence"):
        store.append(event("evt-1", at=NOW + timedelta(seconds=1)))
    assert store.get_run("run-1")["event_count"] == 1


def test_run_requires_start_and_only_one_terminal_event():
    store = IngestionEventStore()
    with pytest.raises(ValueError, match="first event.*started"):
        store.append(event("evt-progress", "progress"))
    store.append(event("evt-start"))
    store.append(event("evt-done", "completed", at=NOW + timedelta(seconds=2)))
    with pytest.raises(ValueError, match="terminal"):
        store.append(event("evt-late", "progress", at=NOW + timedelta(seconds=3)))


def test_source_and_scope_are_immutable_within_a_run():
    store = IngestionEventStore()
    store.append(event("evt-start"))
    changed_scope = IngestionRunEvent(
        event_id="evt-next", run_id="run-1", event_type="progress",
        source="api-football-fixtures",
        scope={"sport_id": "basketball", "provider_id": "provider-a"},
        occurred_at_utc=NOW + timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="source and scope"):
        store.append(changed_scope)


@pytest.mark.parametrize(
    "updates",
    [
        {"records_received": 4, "records_parsed": 5},
        {"records_received": 9, "records_parsed": 6, "records_accepted": 7},
        {"records_received": 10, "records_parsed": 8, "records_accepted": 7,
         "records_rejected": 2},
    ],
)
def test_invalid_counter_relationships_are_rejected(updates):
    with pytest.raises(ValueError):
        event("evt-start", **updates)


def test_counters_cannot_decrease_and_boolean_is_not_integer():
    store = IngestionEventStore()
    store.append(event("evt-start"))
    store.append(event(
        "evt-progress", "progress", at=NOW + timedelta(seconds=1),
        records_received=10, records_parsed=8, records_accepted=6,
    ))
    with pytest.raises(ValueError, match="cannot decrease"):
        store.append(event(
            "evt-progress-2", "progress", at=NOW + timedelta(seconds=2),
            records_received=9, records_parsed=8, records_accepted=6,
        ))
    with pytest.raises(ValueError, match="non-negative integer"):
        event("evt-bool", "progress", records_received=True)


def test_failed_event_requires_error_code_and_terminal_status_is_explicit():
    with pytest.raises(ValueError, match="requires error_code"):
        event("evt-failed", "failed")
    store = IngestionEventStore()
    store.append(event("evt-start"))
    store.append(event(
        "evt-failed", "failed", at=NOW + timedelta(seconds=1),
        error_code="provider_timeout",
    ))
    assert store.get_run("run-1")["status"] == "failed"


def test_timestamp_regression_is_preserved_and_flagged_not_silently_rewritten():
    store = IngestionEventStore()
    store.append(event("evt-start", at=NOW))
    store.append(event("evt-progress", "progress", at=NOW - timedelta(seconds=3)))
    run = store.get_run("run-1")
    assert run["events"][1]["occurred_at_utc"].startswith("2026-12-24T07:59:57")
    assert run["events"][1]["timestamp_order_anomaly"] is True
    assert run["timestamp_order_anomaly"] is True


def test_run_pagination_and_sport_filter_report_full_filtered_total():
    store = IngestionEventStore()
    for i in range(3):
        store.append(event(
            f"football-start-{i}", run_id=f"football-{i}",
            at=NOW + timedelta(seconds=i),
        ))
    basketball = IngestionRunEvent(
        event_id="basketball-start", run_id="basketball-1",
        event_type="started", source="provider-b",
        scope={"sport_id": "basketball", "provider_id": "provider-b"},
        occurred_at_utc=NOW + timedelta(seconds=5),
    )
    store.append(basketball)
    page = store.list_runs(sport_id="football", limit=2, offset=0)
    assert page["total"] == 3
    assert page["returned"] == 2
    assert page["next_offset"] == 2
    assert page["summary_scope"] == "full_filtered_population"
    assert all(item["scope"]["sport_id"] == "football" for item in page["items"])
    second = store.list_runs(sport_id="football", limit=2, offset=2)
    assert second["returned"] == 1
    assert second["next_offset"] is None


def test_invalid_pagination_and_unknown_run_are_handled():
    store = IngestionEventStore()
    assert store.get_run("missing") is None
    for kwargs in ({"limit": 0}, {"limit": True}, {"offset": -1}, {"offset": False}):
        with pytest.raises(ValueError):
            store.list_runs(**kwargs)


def test_sqlite_triggers_reject_update_and_delete(tmp_path):
    store = IngestionEventStore(tmp_path / "immutable.sqlite")
    store.append(event("evt-start"))
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("UPDATE ingestion_run_events SET source='rewritten'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("DELETE FROM ingestion_run_events")


def test_concurrent_duplicate_event_delivery_has_one_durable_record(tmp_path):
    path = tmp_path / "concurrent.sqlite"
    first = IngestionEventStore(path)
    second = IngestionEventStore(path)
    item = event("evt-concurrent")

    def append(store):
        return store.append(item)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda store: append(store), (first, second)))
    assert results == [1, 1]
    assert first.get_run("run-1")["event_count"] == 1
    first.close()
    second.close()


def test_event_validation_requires_explicit_sport_scope_and_digest_shape():
    with pytest.raises(ValueError, match="sport_id"):
        IngestionRunEvent(
            event_id="evt", run_id="run", event_type="started",
            source="worker", scope={"provider_id": "provider-a"},
            occurred_at_utc=NOW,
        )
    with pytest.raises(ValueError, match="64-character"):
        event("evt-bad-digest", payload_sha256="not-a-digest")


def test_running_activity_freshness_has_explicit_threshold_and_clock_skew():
    store = IngestionEventStore()
    store.append(event("evt-start"))
    fresh = store.get_run("run-1", as_of_utc=NOW + timedelta(seconds=30), freshness_threshold_seconds=60)
    stale = store.get_run("run-1", as_of_utc=NOW + timedelta(seconds=61), freshness_threshold_seconds=60)
    future = store.get_run("run-1", as_of_utc=NOW - timedelta(seconds=1), freshness_threshold_seconds=60)
    assert fresh["activity_freshness"] == "fresh"
    assert fresh["activity_age_seconds"] == 30
    assert stale["activity_freshness"] == "stale"
    assert stale["activity_age_seconds"] == 61
    assert future["activity_freshness"] == "clock_skew"


def test_terminal_run_activity_is_not_marked_stale():
    store = IngestionEventStore()
    store.append(event("evt-start"))
    store.append(event("evt-done", "completed", at=NOW + timedelta(seconds=1)))
    result = store.get_run("run-1", as_of_utc=NOW + timedelta(days=30), freshness_threshold_seconds=1)
    assert result["activity_freshness"] == "terminal"


def test_run_list_exposes_freshness_metadata_and_rejects_invalid_threshold():
    store = IngestionEventStore()
    store.append(event("evt-start"))
    result = store.list_runs(as_of_utc=NOW + timedelta(seconds=901), freshness_threshold_seconds=900)
    assert result["items"][0]["activity_freshness"] == "stale"
    assert result["evaluated_at_utc"].endswith("Z")
    for threshold in (0, -1, True, 1.5):
        with pytest.raises(ValueError, match="freshness_threshold_seconds"):
            store.list_runs(freshness_threshold_seconds=threshold)

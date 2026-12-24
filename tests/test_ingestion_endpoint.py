import base64
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.operations.ingestion import IngestionEventStore, IngestionRunEvent
from omegaplus_engine.serve import create_app


NOW = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)


def _seed(path):
    store = IngestionEventStore(path)
    scope = {"sport_id": "football", "provider_id": "provider-a"}
    store.append(IngestionRunEvent(
        event_id="run-1-start", run_id="run-1", event_type="started",
        source="api-football-fixtures", scope=scope, occurred_at_utc=NOW,
    ))
    store.append(IngestionRunEvent(
        event_id="run-1-done", run_id="run-1", event_type="completed",
        source="api-football-fixtures", scope=scope,
        occurred_at_utc=NOW + timedelta(seconds=10),
        records_received=12, records_parsed=12, records_accepted=10,
        records_rejected=1, records_quarantined=1,
    ))
    store.append(IngestionRunEvent(
        event_id="run-2-start", run_id="run-2", event_type="started",
        source="api-football-fixtures",
        scope={"sport_id": "basketball", "provider_id": "provider-a"},
        occurred_at_utc=NOW + timedelta(seconds=20),
    ))
    store.close()


def _auth():
    token = base64.b64encode(b"admin:long-test-password-123").decode("ascii")
    return f"Basic {token}"


def _request(app, *, query="", authorization=None):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/api/v1/admin/ingestion-runs",
        "QUERY_STRING": query,
    }
    if authorization is not None:
        environ["HTTP_AUTHORIZATION"] = authorization
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], json.loads(body)


def _app(database=None):
    settings = {
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
    }
    if database is not None:
        settings["OMEGAPLUS_INGESTION_EVENTS_DB"] = str(database)
    return create_app(settings)


def test_ingestion_runs_endpoint_requires_authentication(tmp_path):
    database = tmp_path / "events.sqlite"
    _seed(database)
    status, headers, body = _request(_app(database))
    assert status == "401 Unauthorized"
    assert body == {"error": "unauthorized"}
    assert "WWW-Authenticate" in headers


def test_ingestion_runs_endpoint_returns_filtered_paginated_read_model(tmp_path):
    database = tmp_path / "events.sqlite"
    _seed(database)
    status, headers, body = _request(
        _app(database), query="sport_id=football&source=api-football-fixtures&limit=1",
        authorization=_auth(),
    )
    assert status == "200 OK"
    assert headers["Cache-Control"] == "no-store"
    assert body["total"] == 1
    assert body["returned"] == 1
    assert body["items"][0]["run_id"] == "run-1"
    assert body["items"][0]["status"] == "completed"
    assert body["items"][0]["counters"]["records_accepted"] == 10


def test_ingestion_runs_endpoint_returns_single_run_event_history(tmp_path):
    database = tmp_path / "events.sqlite"
    _seed(database)
    status, _, body = _request(
        _app(database), query="run_id=run-1", authorization=_auth(),
    )
    assert status == "200 OK"
    assert body["run_id"] == "run-1"
    assert body["status"] == "completed"
    assert body["event_count"] == 2
    assert body["events"][0]["event_type"] == "started"


def test_ingestion_runs_endpoint_returns_not_found_for_unknown_run(tmp_path):
    database = tmp_path / "events.sqlite"
    _seed(database)
    status, _, body = _request(
        _app(database), query="run_id=missing", authorization=_auth(),
    )
    assert status == "404 Not Found"
    assert body == {"error": "ingestion_run_not_found"}


def test_ingestion_runs_endpoint_rejects_unknown_repeated_blank_and_mixed_queries(tmp_path):
    database = tmp_path / "events.sqlite"
    _seed(database)
    for query in (
        "unknown=x",
        "sport_id=football&sport_id=basketball",
        "source=%20",
        "run_id=run-1&sport_id=football",
        "limit=501",
    ):
        status, _, body = _request(
            _app(database), query=query, authorization=_auth(),
        )
        assert status == "400 Bad Request"
        assert body == {"error": "invalid_ingestion_runs_query"}


def test_ingestion_runs_endpoint_does_not_create_unconfigured_database():
    status, _, body = _request(_app(), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body == {"error": "ingestion_event_store_not_configured"}


def test_ingestion_runs_endpoint_does_not_create_configured_missing_database(tmp_path):
    database = tmp_path / "missing.sqlite"
    status, _, body = _request(_app(database), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body == {"error": "ingestion_event_store_unavailable"}
    assert not database.exists()


def test_ingestion_runs_endpoint_uses_read_only_database_access(tmp_path):
    database = tmp_path / "events.sqlite"
    _seed(database)
    before = database.read_bytes()
    status, _, body = _request(
        _app(database), query="sport_id=football", authorization=_auth(),
    )
    assert status == "200 OK"
    assert body["total"] == 1
    assert database.read_bytes() == before


def test_ingestion_store_read_only_mode_rejects_writes_without_creating_files(tmp_path):
    database = tmp_path / "events.sqlite"
    _seed(database)
    reader = IngestionEventStore(database, read_only=True)
    assert reader.list_runs()["total"] == 2
    with pytest.raises(sqlite3.OperationalError):
        reader.append(IngestionRunEvent(
            event_id="new-event", run_id="new-run", event_type="started",
            source="provider", scope={"sport_id": "football"},
            occurred_at_utc=NOW,
        ))
    reader.close()

    missing = tmp_path / "missing-read-only.sqlite"
    with pytest.raises(FileNotFoundError):
        IngestionEventStore(missing, read_only=True)
    assert not missing.exists()


def test_ingestion_store_read_only_rejects_memory_database():
    with pytest.raises(ValueError, match="file-backed"):
        IngestionEventStore(":memory:", read_only=True)


def test_ingestion_runs_endpoint_validates_and_returns_activity_freshness(tmp_path):
    database = tmp_path / "events.sqlite"
    _seed(database)
    status, _, body = _request(
        _app(database), query="run_id=run-2&freshness_threshold_seconds=60",
        authorization=_auth(),
    )
    assert status == "200 OK"
    assert body["activity_freshness"] in {"fresh", "stale", "clock_skew"}
    assert body["freshness_threshold_seconds"] == 60
    status, _, error = _request(
        _app(database), query="sport_id=football&freshness_threshold_seconds=0",
        authorization=_auth(),
    )
    assert status == "400 Bad Request"
    assert error == {"error": "invalid_ingestion_runs_query"}

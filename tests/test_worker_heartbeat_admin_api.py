import base64
import json
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.operations.worker_heartbeat import (
    WorkerHeartbeat,
    WorkerHeartbeatStore,
)
from omegaplus_engine.serve import create_app

NOW = datetime.now(timezone.utc)


def _auth():
    token = base64.b64encode(b"admin:long-test-password-123").decode("ascii")
    return "Basic " + token


def _request(app, *, query="", authorization=None):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/api/v1/admin/worker-heartbeats",
        "QUERY_STRING": query,
    }
    if authorization:
        environ["HTTP_AUTHORIZATION"] = authorization
    captured = {}

    def start_response(status, headers):
        captured["status"], captured["headers"] = status, dict(headers)

    body = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], json.loads(body)


def _heartbeat(**changes):
    values = {
        "heartbeat_id": "instance-one:1",
        "worker_name": "data-acquisition-supervisor",
        "instance_id": "instance-one",
        "sequence": 1,
        "status": "running",
        "observed_at_utc": NOW,
        "started_at_utc": NOW,
        "heartbeat_interval_seconds": 30,
        "configuration": {"results_enabled": False, "statistics_enabled": False},
    }
    values.update(changes)
    return WorkerHeartbeat(**values)


def _seed(path):
    store = WorkerHeartbeatStore(path)
    store.append(_heartbeat())
    store.append(_heartbeat(
        heartbeat_id="instance-two:1",
        worker_name="statistics-worker",
        instance_id="instance-two",
        observed_at_utc=NOW - timedelta(hours=1),
        started_at_utc=NOW - timedelta(hours=1),
        configuration={"results_enabled": False, "statistics_enabled": True},
    ))
    store.close()


def _app(path=None):
    settings = {
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
    }
    if path is not None:
        settings["OMEGAPLUS_SCHEDULER_DB"] = str(path)
    return create_app(settings)


def test_worker_heartbeat_endpoint_requires_authentication(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    status, headers, body = _request(_app(path))
    assert status == "401 Unauthorized"
    assert body == {"error": "unauthorized"}
    assert "WWW-Authenticate" in headers


def test_worker_heartbeat_endpoint_returns_read_only_freshness_snapshot(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    before = path.read_bytes()
    status, headers, body = _request(
        _app(path),
        query="worker_name=data-acquisition-supervisor&freshness_threshold_seconds=90",
        authorization=_auth(),
    )
    assert status == "200 OK"
    assert headers["Cache-Control"] == "no-store"
    assert body["total"] == body["returned"] == 1
    item = body["items"][0]
    assert item["worker_name"] == "data-acquisition-supervisor"
    assert item["freshness_state"] == "fresh"
    assert "lease_token" not in item
    assert body["interpretation"].endswith("not_child_task_completion_or_provider_health")
    assert path.read_bytes() == before


def test_worker_heartbeat_endpoint_filters_stale_instances(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    status, _, body = _request(
        _app(path),
        query="worker_name=statistics-worker&freshness_threshold_seconds=90",
        authorization=_auth(),
    )
    assert status == "200 OK"
    assert body["total"] == 1
    assert body["items"][0]["freshness_state"] == "stale"


@pytest.mark.parametrize(
    "query",
    [
        "unexpected=value",
        "worker_name=one&worker_name=two",
        "worker_name=",
        "limit=0",
        "limit=201",
        "offset=-1",
        "limit=1.5",
        "freshness_threshold_seconds=0",
    ],
)
def test_worker_heartbeat_endpoint_rejects_invalid_queries(tmp_path, query):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    status, _, body = _request(_app(path), query=query, authorization=_auth())
    assert status == "400 Bad Request"
    assert body["error"] == "invalid_worker_heartbeat_query"


def test_worker_heartbeat_endpoint_missing_configuration_returns_503():
    status, _, body = _request(_app(), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body["error"] == "worker_heartbeat_database_not_configured"


def test_worker_heartbeat_endpoint_missing_database_does_not_create_it(tmp_path):
    path = tmp_path / "missing.sqlite"
    status, _, body = _request(_app(path), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body["error"] == "worker_heartbeat_database_unavailable"
    assert not path.exists()


def test_worker_heartbeat_endpoint_supports_pagination(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    status, _, body = _request(
        _app(path), query="limit=1&offset=1", authorization=_auth()
    )
    assert status == "200 OK"
    assert body["total"] == 2
    assert body["returned"] == 1
    assert body["offset"] == 1


def test_worker_heartbeat_endpoint_incompatible_database_fails_closed_without_mutation(tmp_path):
    import sqlite3

    path = tmp_path / "incompatible.sqlite"
    with sqlite3.connect(path) as database:
        database.execute("CREATE TABLE unrelated_records (value TEXT NOT NULL)")
        database.execute("INSERT INTO unrelated_records VALUES ('preserve-me')")
    before = path.read_bytes()

    status, _, body = _request(_app(path), authorization=_auth())

    assert status == "503 Service Unavailable"
    assert body == {"error": "worker_heartbeat_database_unavailable"}
    assert path.read_bytes() == before
    with sqlite3.connect(path) as database:
        assert database.execute(
            "SELECT value FROM unrelated_records"
        ).fetchone() == ("preserve-me",)
        assert database.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        ).fetchall() == [("unrelated_records",)]

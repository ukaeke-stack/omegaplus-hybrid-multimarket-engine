import base64
import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.operations.incidents import IncidentEvent, IncidentEventStore
from omegaplus_engine.serve import create_app

NOW = datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc)
SCOPE = {"sport_id": "football", "provider_id": "provider-a"}

def _seed(path):
    store = IncidentEventStore(path)
    store.append(IncidentEvent(
        event_id="e1", incident_id="incident-a", event_type="opened",
        severity="high", category="provider", source="provider-a-monitor",
        scope=SCOPE, actor="ops:one", summary="Provider request failures",
        occurred_at_utc=NOW, evidence_refs=("poll-window:1",),
    ))
    store.append(IncidentEvent(
        event_id="e2", incident_id="incident-b", event_type="opened",
        severity="low", category="worker", source="worker-monitor",
        scope={"sport_id": "football", "worker_id": "worker-1"},
        actor="ops:two", summary="Worker restart requested",
        occurred_at_utc=NOW, evidence_refs=("worker-event:2",),
    ))
    store.append(IncidentEvent(
        event_id="e3", incident_id="incident-a", event_type="acknowledged",
        severity="critical", category="provider", source="provider-a-monitor",
        scope=SCOPE, actor="ops:two", summary="Incident escalated",
        occurred_at_utc=NOW, evidence_refs=("poll-window:3",),
    ))
    store.close()

def _auth():
    token = base64.b64encode(b"admin:long-test-password-123").decode("ascii")
    return "Basic " + token

def _app(path=None):
    settings = {
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
    }
    if path is not None:
        settings["OMEGAPLUS_INCIDENT_EVENTS_DB"] = str(path)
    return create_app(settings)

def _request(app, query="", authorization=None):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/api/v1/admin/incidents",
        "QUERY_STRING": query,
    }
    if authorization:
        environ["HTTP_AUTHORIZATION"] = authorization
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)
    body = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], json.loads(body)

def test_incident_endpoint_requires_authentication(tmp_path):
    path = tmp_path / "incidents.sqlite"
    _seed(path)
    status, headers, body = _request(_app(path))
    assert status == "401 Unauthorized"
    assert body == {"error": "unauthorized"}
    assert "WWW-Authenticate" in headers

def test_incident_endpoint_returns_filtered_latest_incident_projection(tmp_path):
    path = tmp_path / "incidents.sqlite"
    _seed(path)
    status, headers, body = _request(
        _app(path), query="severity=critical&category=provider",
        authorization=_auth(),
    )
    assert status == "200 OK"
    assert headers["Cache-Control"] == "no-store"
    assert body["total"] == 1
    assert body["items"][0]["incident_id"] == "incident-a"
    assert body["items"][0]["severity"] == "critical"
    assert body["items"][0]["event_count"] == 2

def test_incident_endpoint_returns_full_event_history_by_id(tmp_path):
    path = tmp_path / "incidents.sqlite"
    _seed(path)
    status, _, body = _request(
        _app(path), query="incident_id=incident-a", authorization=_auth()
    )
    assert status == "200 OK"
    assert body["status"] == "acknowledged"
    assert [event["event_id"] for event in body["events"]] == ["e1", "e3"]

def test_incident_endpoint_returns_404_for_unknown_incident(tmp_path):
    path = tmp_path / "incidents.sqlite"
    _seed(path)
    status, _, body = _request(
        _app(path), query="incident_id=missing", authorization=_auth()
    )
    assert status == "404 Not Found"
    assert body["error"] == "incident_not_found"

@pytest.mark.parametrize("query", [
    "unknown=x", "status=bogus", "limit=201", "limit=1&limit=2",
    "incident_id=incident-a&status=open", "source=",
])
def test_incident_endpoint_rejects_invalid_queries(tmp_path, query):
    path = tmp_path / "incidents.sqlite"
    _seed(path)
    status, _, body = _request(_app(path), query=query, authorization=_auth())
    assert status == "400 Bad Request"
    assert body["error"] == "invalid_incidents_query"

def test_incident_endpoint_missing_configuration_returns_503():
    status, _, body = _request(_app(), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body["error"] == "incident_event_store_not_configured"

def test_incident_endpoint_missing_database_does_not_create_file(tmp_path):
    path = tmp_path / "missing.sqlite"
    status, _, body = _request(_app(path), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body["error"] == "incident_event_store_unavailable"
    assert not path.exists()

def test_incident_endpoint_does_not_mutate_persisted_events(tmp_path):
    path = tmp_path / "incidents.sqlite"
    _seed(path)
    before = IncidentEventStore(path, read_only=True)
    initial = before.list_incidents()
    before.close()
    status, _, body = _request(_app(path), authorization=_auth())
    assert status == "200 OK"
    after = IncidentEventStore(path, read_only=True)
    assert after.list_incidents() == initial
    after.close()

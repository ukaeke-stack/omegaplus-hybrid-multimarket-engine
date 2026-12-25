import base64
import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.markets.polling import ProviderPollingRegistry
from omegaplus_engine.serve import create_app

NOW = datetime.now(timezone.utc)
ALLOWLIST = frozenset({"provider-a", "provider-b"})


def _auth():
    token = base64.b64encode(b"admin:long-test-password-123").decode("ascii")
    return "Basic " + token


def _request(app, *, query="", authorization=None):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/api/v1/admin/provider-polling-state",
        "QUERY_STRING": query,
    }
    if authorization:
        environ["HTTP_AUTHORIZATION"] = authorization
    captured = {}

    def start_response(status, headers):
        captured["status"], captured["headers"] = status, dict(headers)

    body = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], json.loads(body)


def _seed(path):
    registry = ProviderPollingRegistry(path, lease_seconds=300)
    for provider in ALLOWLIST:
        registry.register(provider, 900, authorized_providers=ALLOWLIST, now=NOW)
    token = registry.claim_due(
        "provider-a", authorized_providers=ALLOWLIST, now=NOW
    )
    assert token
    return token


def _app(path=None):
    settings = {
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
    }
    if path is not None:
        settings["OMEGAPLUS_SCHEDULER_DB"] = str(path)
    return create_app(settings)


def test_provider_polling_endpoint_requires_authentication(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    status, headers, body = _request(_app(path))
    assert status == "401 Unauthorized"
    assert body == {"error": "unauthorized"}
    assert "WWW-Authenticate" in headers


def test_provider_polling_endpoint_returns_read_only_lease_snapshot(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    before = path.read_bytes()
    status, headers, body = _request(
        _app(path), query="provider_id=provider-a", authorization=_auth()
    )
    assert status == "200 OK"
    assert headers["Cache-Control"] == "no-store"
    assert body["total"] == body["returned"] == 1
    item = body["items"][0]
    assert item["provider_id"] == "provider-a"
    assert item["lease_state"] == "lease_active"
    assert item["schedule_state"] == "in_progress"
    assert "lease_token" not in item
    assert body["interpretation"].endswith("not_worker_process_liveness_or_provider_health")
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "query",
    [
        "unexpected=value",
        "provider_id=provider-a&provider_id=provider-b",
        "provider_id=",
        "limit=0",
        "limit=201",
        "offset=-1",
        "limit=1.5",
    ],
)
def test_provider_polling_endpoint_rejects_invalid_queries(tmp_path, query):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    status, _, body = _request(_app(path), query=query, authorization=_auth())
    assert status == "400 Bad Request"
    assert body["error"] == "invalid_provider_polling_state_query"


def test_provider_polling_endpoint_missing_configuration_returns_503():
    status, _, body = _request(_app(), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body["error"] == "provider_polling_database_not_configured"


def test_provider_polling_endpoint_missing_database_does_not_create_it(tmp_path):
    path = tmp_path / "missing.sqlite"
    status, _, body = _request(_app(path), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body["error"] == "provider_polling_database_unavailable"
    assert not path.exists()


def test_provider_polling_endpoint_supports_pagination(tmp_path):
    path = tmp_path / "scheduler.sqlite"
    _seed(path)
    status, _, body = _request(
        _app(path), query="limit=1&offset=1", authorization=_auth()
    )
    assert status == "200 OK"
    assert body["total"] == 2
    assert body["returned"] == 1
    assert body["offset"] == 1

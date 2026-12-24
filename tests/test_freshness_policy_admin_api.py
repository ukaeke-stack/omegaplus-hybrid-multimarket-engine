import base64
import json
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.operations.freshness_policy import FreshnessPolicy
from omegaplus_engine.operations.freshness_policy_store import FreshnessPolicyStore
from omegaplus_engine.serve import create_app

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def _auth():
    token = base64.b64encode(b"admin:long-test-password-123").decode("ascii")
    return "Basic " + token


def _request(app, *, query="", authorization=None):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/api/v1/admin/freshness-policies",
        "QUERY_STRING": query,
    }
    if authorization:
        environ["HTTP_AUTHORIZATION"] = authorization
    captured = {}

    def start_response(status, headers):
        captured["status"], captured["headers"] = status, dict(headers)

    body = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], json.loads(body)


def _policy(**changes):
    values = {
        "policy_id": "provider-a-fixture-poll",
        "version": 1,
        "source": "provider-a-poller",
        "operation": "fixture_poll",
        "scope": {"sport_id": "football", "provider_id": "provider-a"},
        "freshness_seconds": 420,
        "valid_from_utc": NOW - timedelta(days=1),
        "evidence_ref": "measurement:cadence-1",
    }
    values.update(changes)
    return FreshnessPolicy(**values)


def _seed(path):
    store = FreshnessPolicyStore(path)
    store.register(_policy())
    store.register(_policy(
        policy_id="provider-a-result-poll",
        operation="result_poll",
        version=1,
    ))
    store.close()


def _app(path=None):
    settings = {
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
    }
    if path is not None:
        settings["OMEGAPLUS_FRESHNESS_POLICIES_DB"] = str(path)
    return create_app(settings)


def test_freshness_policy_endpoint_requires_authentication(tmp_path):
    path = tmp_path / "policies.sqlite"
    _seed(path)
    status, headers, body = _request(_app(path))
    assert status == "401 Unauthorized"
    assert body == {"error": "unauthorized"}
    assert "WWW-Authenticate" in headers


def test_freshness_policy_endpoint_returns_filtered_read_only_snapshot(tmp_path):
    path = tmp_path / "policies.sqlite"
    _seed(path)
    before = path.read_bytes()
    status, headers, body = _request(
        _app(path),
        query="source=provider-a-poller&operation=fixture_poll",
        authorization=_auth(),
    )
    assert status == "200 OK"
    assert headers["Cache-Control"] == "no-store"
    assert body["total"] == 1
    assert body["returned"] == 1 if "returned" in body else len(body["items"]) == 1
    item = body["items"][0]
    assert item["policy_id"] == "provider-a-fixture-poll"
    assert item["policy_status"] == "provisional"
    assert item["scope"] == {"sport_id": "football", "provider_id": "provider-a"}
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "query",
    [
        "unexpected=value",
        "source=provider-a&source=provider-b",
        "source=",
        "limit=0",
        "limit=501",
        "offset=-1",
        "limit=1.5",
    ],
)
def test_freshness_policy_endpoint_rejects_invalid_queries(tmp_path, query):
    path = tmp_path / "policies.sqlite"
    _seed(path)
    status, _, body = _request(_app(path), query=query, authorization=_auth())
    assert status == "400 Bad Request"
    assert body["error"] == "invalid_freshness_policy_query"


def test_freshness_policy_endpoint_missing_configuration_returns_503(tmp_path):
    status, _, body = _request(_app(), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body["error"] == "freshness_policy_store_not_configured"


def test_freshness_policy_endpoint_missing_database_does_not_create_it(tmp_path):
    path = tmp_path / "missing.sqlite"
    status, _, body = _request(_app(path), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body["error"] == "freshness_policy_store_unavailable"
    assert not path.exists()


def test_freshness_policy_endpoint_supports_pagination(tmp_path):
    path = tmp_path / "policies.sqlite"
    _seed(path)
    status, _, body = _request(
        _app(path), query="limit=1&offset=1", authorization=_auth()
    )
    assert status == "200 OK"
    assert body["total"] == 2
    assert len(body["items"]) == 1
    assert body["offset"] == 1


def test_freshness_policy_endpoint_rejects_incompatible_existing_schema_without_mutation(tmp_path):
    path = tmp_path / "incompatible.sqlite"
    import sqlite3

    connection = sqlite3.connect(path)
    connection.execute(
        "CREATE TABLE freshness_policies (policy_id TEXT PRIMARY KEY, version INTEGER)"
    )
    connection.commit()
    connection.close()
    before = path.read_bytes()

    status, _, body = _request(_app(path), authorization=_auth())

    assert status == "503 Service Unavailable"
    assert body["error"] == "freshness_policy_store_unavailable"
    assert path.read_bytes() == before

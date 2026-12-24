import base64
import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.operations.provider_access import (
    ProviderAccessEvidence,
    ProviderAccessEvidenceStore,
)
from omegaplus_engine.serve import create_app

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


def _auth():
    token = base64.b64encode(b"admin:long-test-password-123").decode("ascii")
    return "Basic " + token


def _request(app, *, query="", authorization=None):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/api/v1/admin/provider-access-evidence",
        "QUERY_STRING": query,
    }
    if authorization:
        environ["HTTP_AUTHORIZATION"] = authorization
    captured = {}

    def start_response(status, headers):
        captured["status"], captured["headers"] = status, dict(headers)

    body = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], json.loads(body)


def _evidence(**changes):
    values = {
        "evidence_id": "evidence-one",
        "provider_id": "api-football",
        "account_scope_ref": "opaque-account-one",
        "capability": "fixtures",
        "access_status": "connected",
        "observed_at_utc": NOW,
        "source": "operator-check",
        "evidence_ref": "check:one",
    }
    values.update(changes)
    return ProviderAccessEvidence(**values)


def _seed(path):
    store = ProviderAccessEvidenceStore(path)
    store.append(_evidence())
    store.append(_evidence(
        evidence_id="evidence-two",
        account_scope_ref="opaque-account-two",
        capability="results",
        access_status="unauthorized",
    ))
    store.close()


def _app(path=None):
    settings = {
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
    }
    if path is not None:
        settings["OMEGAPLUS_PROVIDER_ACCESS_EVIDENCE_DB"] = str(path)
    return create_app(settings)


def test_provider_access_endpoint_requires_authentication(tmp_path):
    path = tmp_path / "access.sqlite"
    _seed(path)
    status, headers, body = _request(_app(path))
    assert status == "401 Unauthorized"
    assert body == {"error": "unauthorized"}
    assert "WWW-Authenticate" in headers


def test_provider_access_endpoint_returns_filtered_account_scoped_snapshot(tmp_path):
    path = tmp_path / "access.sqlite"
    _seed(path)
    before = path.read_bytes()
    status, headers, body = _request(
        _app(path),
        query="provider_id=api-football&account_scope_ref=opaque-account-one&capability=fixtures",
        authorization=_auth(),
    )
    assert status == "200 OK"
    assert headers["Cache-Control"] == "no-store"
    assert body["total"] == body["returned"] == 1
    item = body["items"][0]
    assert item["account_scope_ref"] == "opaque-account-one"
    assert item["access_status"] == "connected"
    assert body["interpretation"].endswith("not_legal_rights_or_prediction_readiness")
    assert path.read_bytes() == before


@pytest.mark.parametrize(
    "query",
    [
        "unexpected=value",
        "provider_id=api-football&provider_id=other",
        "provider_id=",
        "access_status=healthy",
        "limit=0",
        "limit=501",
        "offset=-1",
        "limit=1.5",
    ],
)
def test_provider_access_endpoint_rejects_invalid_queries(tmp_path, query):
    path = tmp_path / "access.sqlite"
    _seed(path)
    status, _, body = _request(_app(path), query=query, authorization=_auth())
    assert status == "400 Bad Request"
    assert body["error"] == "invalid_provider_access_evidence_query"


def test_provider_access_endpoint_missing_configuration_returns_503():
    status, _, body = _request(_app(), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body["error"] == "provider_access_evidence_store_not_configured"


def test_provider_access_endpoint_missing_database_does_not_create_it(tmp_path):
    path = tmp_path / "missing.sqlite"
    status, _, body = _request(_app(path), authorization=_auth())
    assert status == "503 Service Unavailable"
    assert body["error"] == "provider_access_evidence_store_unavailable"
    assert not path.exists()


def test_provider_access_endpoint_supports_pagination(tmp_path):
    path = tmp_path / "access.sqlite"
    _seed(path)
    status, _, body = _request(
        _app(path), query="limit=1&offset=1", authorization=_auth()
    )
    assert status == "200 OK"
    assert body["total"] == 2
    assert body["returned"] == 1
    assert body["offset"] == 1

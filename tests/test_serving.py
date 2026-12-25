"""Deployment runtime contract tests."""
from __future__ import annotations

import base64
import json

import pytest
from wsgiref.util import setup_testing_defaults

from omegaplus_engine.serve import create_app


def request(app, path="/api/v1/health", authorization=None, method="GET"):
    environ = {}
    setup_testing_defaults(environ)
    environ.update({"REQUEST_METHOD": method, "PATH_INFO": path})
    if authorization:
        environ["HTTP_AUTHORIZATION"] = authorization
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(app(environ, start_response))
    return captured, json.loads(body)


def basic_auth(username="operator", password="long-test-password"):
    token = base64.b64encode(f"{username}:{password}".encode()).decode()
    return f"Basic {token}"


def test_health_is_public_and_never_claims_prediction_readiness():
    response, body = request(create_app({}), "/api/v1/health")
    assert response["status"] == "200 OK"
    assert body["status"] == "running"
    assert body["readiness"] == "not_ready"
    assert body["prediction_serving"] is False


def test_healthz_alias_is_available():
    response, body = request(create_app({}), "/healthz")
    assert response["status"] == "200 OK"
    assert body["service"] == "omegaplus-hybrid-engine"


def test_api_requires_configured_authentication():
    app = create_app(
        {"OMEGAPLUS_ACCESS_USER": "operator", "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password"}
    )
    response, body = request(app, "/api/v1/predictions")
    assert response["status"] == "401 Unauthorized"
    assert body["error"] == "unauthorized"
    assert "WWW-Authenticate" in response["headers"]
    assert response["headers"]["Content-Length"] == str(len(b'{"error":"unauthorized"}'))


def test_predictions_remain_disabled_even_for_authenticated_user():
    app = create_app(
        {"OMEGAPLUS_ACCESS_USER": "operator", "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password"}
    )
    response, body = request(
        app, "/api/v1/predictions", authorization=basic_auth()
    )
    assert response["status"] == "503 Service Unavailable"
    assert body["error"] == "prediction_serving_not_enabled"


def test_unknown_route_is_not_found_after_authentication():
    app = create_app(
        {"OMEGAPLUS_ACCESS_USER": "operator", "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password"}
    )
    response, body = request(app, "/api/v1/unknown", authorization=basic_auth())
    assert response["status"] == "404 Not Found"
    assert body["error"] == "not_found"


def test_non_get_methods_are_rejected():
    response, body = request(create_app({}), "/api/v1/health", method="POST")
    assert response["status"] == "405 Method Not Allowed"
    assert body["error"] == "method_not_allowed"



def test_protected_api_fails_closed_when_credentials_are_not_configured():
    response, body = request(create_app({}), "/api/v1/predictions")
    assert response["status"] == "503 Service Unavailable"
    assert body["error"] == "service_authentication_not_configured"


def test_malformed_basic_auth_token_is_rejected():
    app = create_app(
        {"OMEGAPLUS_ACCESS_USER": "operator", "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password"}
    )
    response, body = request(
        app, "/api/v1/predictions", authorization="Basic not-valid-base64!"
    )
    assert response["status"] == "401 Unauthorized"
    assert body["error"] == "unauthorized"


def test_health_response_disables_caching():
    response, _ = request(create_app({}), "/healthz")
    assert response["headers"]["Cache-Control"] == "no-store"
    assert response["headers"]["X-Content-Type-Options"] == "nosniff"


def test_all_json_responses_include_baseline_security_headers():
    app = create_app(
        {"OMEGAPLUS_ACCESS_USER": "operator", "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password"}
    )
    responses = [
        request(create_app({}), "/healthz")[0],
        request(app, "/api/v1/predictions")[0],
        request(app, "/api/v1/predictions", authorization=basic_auth())[0],
        request(app, "/api/v1/unknown", authorization=basic_auth())[0],
        request(create_app({}), "/api/v1/health", method="POST")[0],
    ]
    for response in responses:
        headers = response["headers"]
        assert headers["Content-Length"].isdigit()
        assert headers["Cache-Control"] == "no-store"
        assert headers["X-Content-Type-Options"] == "nosniff"
        assert headers["X-Frame-Options"] == "DENY"
        assert headers["Referrer-Policy"] == "no-referrer"
        assert headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
        assert headers["Content-Security-Policy"] == (
            "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"
        )


def test_non_get_response_advertises_allowed_method():
    response, _ = request(create_app({}), "/healthz", method="POST")
    assert response["headers"]["Allow"] == "GET"


def test_service_credentials_require_nontrivial_lengths():
    from omegaplus_engine.serve import _validate_service_credentials

    _validate_service_credentials("operator", "long-test-password")
    for username, password in [
        ("", "long-test-password"),
        ("x", "long-test-password"),
        ("operator", "too-short"),
        ("operator", "x" * 1025),
    ]:
        with pytest.raises(SystemExit):
            _validate_service_credentials(username, password)

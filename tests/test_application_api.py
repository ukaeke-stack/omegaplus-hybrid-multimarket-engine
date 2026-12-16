import base64
import io
import json
from wsgiref.util import setup_testing_defaults

import pytest

from omegaplus_engine.app_server import create_application
from omegaplus_engine.reporting import PredictionPerformanceLedger


def request(app, path, method="GET", query="", authorization=None):
    environ = {}
    setup_testing_defaults(environ)
    environ.update({
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
        "wsgi.input": io.BytesIO(b""),
    })
    if authorization is not None:
        environ["HTTP_AUTHORIZATION"] = authorization
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(app(environ, start_response))
    return captured, body


def basic(user, password):
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return f"Basic {token}"


def publish_real_report(ledger):
    from datetime import datetime, timezone
    ledger.publish_report(
        report_id="integration-report-001",
        report_date_wat="2026-12-16",
        report_type="OMEGAPLUS RESEARCH",
        published_at_utc=datetime(2026, 12, 16, 7, 0, tzinfo=timezone.utc),
        source_manifest={"upstream_run": "verified-run-001"},
        selections=[{
            "selection_id": "selection-001",
            "match_id": "fixture-001",
            "competition": "First Division",
            "home_team": "Home Club",
            "away_team": "Away Club",
            "kickoff_utc": datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc),
            "market": "over_2_5",
            "selection": "Over 2.5 goals",
            "confidence_pct": 68.0,
            "source_refs": ["provider:fixture-001", "model:run-001"],
        }],
    )


def test_api_returns_empty_real_ledger_without_inventing_records(monkeypatch):
    monkeypatch.delenv("OMEGAPLUS_ACCESS_USER", raising=False)
    monkeypatch.delenv("OMEGAPLUS_ACCESS_PASSWORD", raising=False)
    ledger = PredictionPerformanceLedger()
    app = create_application(ledger)
    response, body = request(app, "/api/v1/reports")
    assert response["status"] == "200 OK"
    assert json.loads(body) == {"reports": []}


def test_api_serves_actual_published_report_and_performance(monkeypatch):
    monkeypatch.delenv("OMEGAPLUS_ACCESS_USER", raising=False)
    monkeypatch.delenv("OMEGAPLUS_ACCESS_PASSWORD", raising=False)
    ledger = PredictionPerformanceLedger()
    publish_real_report(ledger)
    app = create_application(ledger)

    response, body = request(app, "/api/v1/reports", query="limit=10")
    assert response["status"] == "200 OK"
    reports = json.loads(body)["reports"]
    assert reports[0]["report_id"] == "integration-report-001"
    assert reports[0]["selection_count"] == 1

    response, body = request(app, "/api/v1/reports/integration-report-001")
    detail = json.loads(body)
    assert response["status"] == "200 OK"
    assert detail["selections"][0]["home_team"] == "Home Club"
    assert detail["source_manifest"]["upstream_run"] == "verified-run-001"

    response, body = request(app, "/api/v1/performance", query="date=2026-12-16")
    assert response["status"] == "200 OK"
    assert json.loads(body)["pending"] == 1


def test_api_rejects_invalid_limit_and_non_get_requests(monkeypatch):
    monkeypatch.delenv("OMEGAPLUS_ACCESS_USER", raising=False)
    monkeypatch.delenv("OMEGAPLUS_ACCESS_PASSWORD", raising=False)
    app = create_application(PredictionPerformanceLedger())
    response, body = request(app, "/api/v1/reports", query="limit=1000")
    assert response["status"] == "400 Bad Request"
    assert json.loads(body)["error"] == "invalid_request"

    response, body = request(app, "/api/v1/reports", method="POST")
    assert response["status"] == "405 Method Not Allowed"


def test_application_serves_bundled_web_interface_assets(monkeypatch):
    monkeypatch.delenv("OMEGAPLUS_ACCESS_USER", raising=False)
    monkeypatch.delenv("OMEGAPLUS_ACCESS_PASSWORD", raising=False)
    app = create_application(PredictionPerformanceLedger())
    response, body = request(app, "/")
    assert response["status"] == "200 OK"
    assert b"OMEGAPLUS" in body
    assert b"Research console" in body

    response, body = request(app, "/assets/app.js")
    assert response["status"] == "200 OK"
    assert b"/api/v1/reports" in body


def test_basic_auth_protects_html_and_api_and_accepts_valid_credentials(monkeypatch):
    monkeypatch.setenv("OMEGAPLUS_ACCESS_USER", "qa-user")
    monkeypatch.setenv("OMEGAPLUS_ACCESS_PASSWORD", "a-long-test-password")
    monkeypatch.setenv("OMEGAPLUS_HOST", "0.0.0.0")
    app = create_application(PredictionPerformanceLedger())

    response, body = request(app, "/")
    assert response["status"] == "401 Unauthorized"
    assert response["headers"]["WWW-Authenticate"].startswith("Basic ")
    assert json.loads(body)["error"] == "authentication_required"

    response, _ = request(app, "/api/v1/health", authorization=basic("qa-user", "wrong"))
    assert response["status"] == "401 Unauthorized"

    response, body = request(
        app, "/api/v1/health",
        authorization=basic("qa-user", "a-long-test-password"),
    )
    assert response["status"] == "200 OK"
    assert json.loads(body)["status"] == "ok"


def test_remote_bind_fails_closed_without_both_credentials(monkeypatch):
    monkeypatch.setenv("OMEGAPLUS_HOST", "0.0.0.0")
    monkeypatch.delenv("OMEGAPLUS_ACCESS_USER", raising=False)
    monkeypatch.delenv("OMEGAPLUS_ACCESS_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="Remote OMEGAPLUS binds require"):
        create_application(PredictionPerformanceLedger())


def test_partial_auth_configuration_fails_closed(monkeypatch):
    monkeypatch.setenv("OMEGAPLUS_ACCESS_USER", "qa-user")
    monkeypatch.delenv("OMEGAPLUS_ACCESS_PASSWORD", raising=False)
    with pytest.raises(RuntimeError, match="must be set together"):
        create_application(PredictionPerformanceLedger())


def test_malformed_basic_auth_is_rejected(monkeypatch):
    monkeypatch.setenv("OMEGAPLUS_ACCESS_USER", "qa-user")
    monkeypatch.setenv("OMEGAPLUS_ACCESS_PASSWORD", "a-long-test-password")
    app = create_application(PredictionPerformanceLedger())
    response, _ = request(app, "/api/v1/status", authorization="Basic !!!")
    assert response["status"] == "401 Unauthorized"


def test_status_exposes_research_only_authorization_without_production_access(monkeypatch):
    monkeypatch.delenv("OMEGAPLUS_ACCESS_USER", raising=False)
    monkeypatch.delenv("OMEGAPLUS_ACCESS_PASSWORD", raising=False)
    app = create_application(PredictionPerformanceLedger())
    response, body = request(app, "/api/v1/status")
    status = json.loads(body)
    assert response["status"] == "200 OK"
    assert status["research_forecast_generation"] == "enabled"
    assert status["research_forecast_publication"] == "enabled"
    assert status["forecast_authorization"] == "research_only_enabled"
    assert status["production_forecasting"] is False
    assert status["production_authorization"] == "not_granted"
    assert status["model_promotion"] is False
    assert status["betting_automation"] is False


def test_report_performance_endpoint_returns_wat_daily_and_cumulative_snapshot(monkeypatch):
    monkeypatch.delenv("OMEGAPLUS_ACCESS_USER", raising=False)
    monkeypatch.delenv("OMEGAPLUS_ACCESS_PASSWORD", raising=False)
    ledger = PredictionPerformanceLedger()
    publish_real_report(ledger)
    app = create_application(ledger)

    response, body = request(app, "/api/v1/reports/integration-report-001/performance")

    snapshot = json.loads(body)
    assert response["status"] == "200 OK"
    assert snapshot["report_date_wat"] == "2026-12-16"
    assert snapshot["timezone"] == "Africa/Lagos"
    assert snapshot["daily"]["published"] == 1
    assert snapshot["daily"]["pending"] == 1
    assert snapshot["report_history"]["report_id"] == "integration-report-001"
    assert snapshot["status"] == "ledger_derived"


def test_report_performance_endpoint_returns_404_for_unknown_report(monkeypatch):
    monkeypatch.delenv("OMEGAPLUS_ACCESS_USER", raising=False)
    monkeypatch.delenv("OMEGAPLUS_ACCESS_PASSWORD", raising=False)
    app = create_application(PredictionPerformanceLedger())

    response, body = request(app, "/api/v1/reports/missing-report/performance")

    assert response["status"] == "404 Not Found"
    assert json.loads(body)["error"] == "record_not_found"

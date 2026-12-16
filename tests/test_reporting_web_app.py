from __future__ import annotations

import base64
from datetime import datetime, timezone
import json

import pytest

from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger
from omegaplus_engine.reporting.web_app import LedgerReadApplication


def _call(app, path, *, method="GET", query="", auth=None):
    captured = {}
    environ = {
        "REQUEST_METHOD": method,
        "PATH_INFO": path,
        "QUERY_STRING": query,
    }
    if auth:
        token = base64.b64encode(auth.encode()).decode()
        environ["HTTP_AUTHORIZATION"] = f"Basic {token}"

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], body


def _ledger():
    ledger = PredictionPerformanceLedger()
    ledger.publish_report(
        report_id="daily-test-1",
        report_date_wat="2026-12-16",
        report_type="omegaplus_over25",
        published_at_utc=datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc),
        selections=[{
            "selection_id": "sel-test-1",
            "match_id": "match-1",
            "competition": "Test League",
            "home_team": "Alpha",
            "away_team": "Beta",
            "kickoff_utc": datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc),
            "market": "over_2_5",
            "selection": "Over 2.5 goals",
            "confidence_pct": 61.5,
            "source_refs": ["provider:test"],
        }],
        source_manifest={"sources": ["provider:test"]},
    )
    return ledger


def test_health_is_public_but_ledger_routes_require_basic_auth():
    app = LedgerReadApplication(_ledger(), username="reader", password="strong-secret")
    status, headers, body = _call(app, "/api/v1/health")
    assert status == "200 OK"
    assert json.loads(body)["status"] == "ok"
    status, headers, body = _call(app, "/api/v1/reports")
    assert status == "401 Unauthorized"
    assert "WWW-Authenticate" in headers


def test_reports_list_detail_and_performance_are_read_only():
    ledger = _ledger()
    app = LedgerReadApplication(ledger, username="reader", password="strong-secret")
    auth = "reader:strong-secret"

    status, _, body = _call(app, "/api/v1/reports", auth=auth)
    assert status == "200 OK"
    assert json.loads(body)["reports"][0]["report_id"] == "daily-test-1"

    status, _, body = _call(app, "/api/v1/reports/daily-test-1", auth=auth)
    assert status == "200 OK"
    detail = json.loads(body)
    assert detail["selections"][0]["market"] == "over_2_5"
    assert detail["selections"][0]["kickoff_wat"].startswith("2026-12-16T16:00")

    status, _, body = _call(app, "/api/v1/performance", query="date=2026-12-16", auth=auth)
    assert status == "200 OK"
    stats = json.loads(body)["daily"]
    assert stats["published"] == 1
    assert stats["pending"] == 1
    assert stats["accuracy_pct"] is None

    assert ledger.performance(report_date_wat="2026-12-16")["published"] == 1


def test_bad_queries_and_non_get_methods_are_rejected():
    app = LedgerReadApplication(_ledger(), username="reader", password="strong-secret")
    auth = "reader:strong-secret"
    assert _call(app, "/api/v1/reports", query="limit=999", auth=auth)[0] == "400 Bad Request"
    assert _call(app, "/api/v1/performance", auth=auth)[0] == "400 Bad Request"
    assert _call(app, "/api/v1/reports", method="POST", auth=auth)[0] == "405 Method Not Allowed"


def test_unknown_report_returns_404():
    app = LedgerReadApplication(_ledger(), username="reader", password="strong-secret")
    status, _, body = _call(app, "/api/v1/reports/missing", auth="reader:strong-secret")
    assert status == "404 Not Found"
    assert json.loads(body)["error"] == "report_not_found"


def test_static_console_requires_authentication_and_serves_same_origin_assets(tmp_path):
    (tmp_path / "index.html").write_text("<main>OMEGAPLUS</main>", encoding="utf-8")
    (tmp_path / "app.js").write_text("window.appReady = true;", encoding="utf-8")
    app = LedgerReadApplication(
        _ledger(), username="reader", password="strong-secret", static_dir=tmp_path
    )

    assert _call(app, "/")[0] == "401 Unauthorized"
    status, headers, body = _call(app, "/", auth="reader:strong-secret")
    assert status == "200 OK"
    assert headers["Content-Type"] == "text/html; charset=utf-8"
    assert body == b"<main>OMEGAPLUS</main>"

    status, headers, body = _call(app, "/app.js", auth="reader:strong-secret")
    assert status == "200 OK"
    assert headers["Content-Type"] == "text/javascript; charset=utf-8"
    assert body == b"window.appReady = true;"


def test_remote_server_refuses_non_persistent_database(monkeypatch):
    from omegaplus_engine.reporting.web_app import main

    monkeypatch.setenv("OMEGAPLUS_HOST", "0.0.0.0")
    monkeypatch.setenv("OMEGAPLUS_ACCESS_USER", "reader")
    monkeypatch.setenv("OMEGAPLUS_ACCESS_PASSWORD", "strong-secret")
    monkeypatch.setenv("OMEGAPLUS_PERFORMANCE_DB", ":memory:")
    with pytest.raises(SystemExit, match="persistent database under /var/data"):
        main()


def test_loopback_host_detection():
    from omegaplus_engine.reporting.web_app import _is_loopback

    assert _is_loopback("127.0.0.1")
    assert _is_loopback("::1")
    assert _is_loopback("localhost")
    assert not _is_loopback("0.0.0.0")
    assert not _is_loopback("192.0.2.10")

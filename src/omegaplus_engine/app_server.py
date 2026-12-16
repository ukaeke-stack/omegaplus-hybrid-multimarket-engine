"""Read-only WSGI application backed by the real OMEGAPLUS publication ledger.

The application never inserts sample fixtures or generates predictions. It
serves only reports and settlement evidence already present in SQLite.
"""
from __future__ import annotations

import base64
import binascii
from datetime import datetime
import hmac
import ipaddress
import json
import os
import sqlite3
from pathlib import Path
from urllib.parse import parse_qs
from socketserver import ThreadingMixIn
from wsgiref.simple_server import WSGIServer, make_server
from zoneinfo import ZoneInfo

from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger
from omegaplus_engine.reporting.performance_snapshot import PerformanceSnapshotService

_WAT = ZoneInfo("Africa/Lagos")
_APP_DIR = Path(__file__).resolve().parent / "static"
_STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/assets/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/assets/styles.css": ("styles.css", "text/css; charset=utf-8"),
}


def _json_response(start_response, status: str, payload: dict, extra_headers=None):
    body = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8")
    headers = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        ("Referrer-Policy", "no-referrer"),
        ("X-Frame-Options", "DENY"),
    ]
    headers.extend(extra_headers or [])
    start_response(status, headers)
    return [body]


def _is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _authorized(environ, username: str, password: str) -> bool:
    header = environ.get("HTTP_AUTHORIZATION", "")
    scheme, separator, encoded = header.partition(" ")
    if not separator or scheme.lower() != "basic" or not encoded:
        return False
    try:
        decoded = base64.b64decode(encoded, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False
    supplied_user, separator, supplied_password = decoded.partition(":")
    if not separator:
        return False
    user_ok = hmac.compare_digest(
        supplied_user.encode("utf-8"), username.encode("utf-8")
    )
    password_ok = hmac.compare_digest(
        supplied_password.encode("utf-8"), password.encode("utf-8")
    )
    return user_ok and password_ok


def create_application(ledger: PredictionPerformanceLedger | None = None):
    """Build a read-only WSGI app; remote binds require HTTP Basic credentials."""
    database = os.environ.get(
        "OMEGAPLUS_PERFORMANCE_DB", "data/omegaplus-performance.sqlite"
    )
    if ledger is None and database != ":memory:":
        Path(database).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)

    username = os.environ.get("OMEGAPLUS_ACCESS_USER", "")
    password = os.environ.get("OMEGAPLUS_ACCESS_PASSWORD", "")
    if bool(username) != bool(password):
        raise RuntimeError(
            "OMEGAPLUS_ACCESS_USER and OMEGAPLUS_ACCESS_PASSWORD must be set together"
        )
    bind_host = os.environ.get("OMEGAPLUS_HOST", "127.0.0.1")
    if not _is_loopback_host(bind_host) and not (username and password):
        raise RuntimeError(
            "Remote OMEGAPLUS binds require OMEGAPLUS_ACCESS_USER and "
            "OMEGAPLUS_ACCESS_PASSWORD; serve behind HTTPS"
        )

    store = ledger or PredictionPerformanceLedger(database)

    def application(environ, start_response):
        if username and not _authorized(environ, username, password):
            return _json_response(
                start_response,
                "401 Unauthorized",
                {"error": "authentication_required"},
                [("WWW-Authenticate", 'Basic realm="OMEGAPLUS", charset="UTF-8"')],
            )

        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "/")
        if method != "GET":
            return _json_response(start_response, "405 Method Not Allowed", {
                "error": "method_not_allowed",
                "message": "This application currently exposes read-only endpoints.",
            })

        if path in _STATIC:
            filename, content_type = _STATIC[path]
            file_path = _APP_DIR / filename
            try:
                body = file_path.read_bytes()
            except OSError:
                return _json_response(start_response, "503 Service Unavailable", {
                    "error": "application_assets_unavailable"
                })
            start_response("200 OK", [
                ("Content-Type", content_type),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-cache"),
                ("X-Content-Type-Options", "nosniff"),
                ("Referrer-Policy", "no-referrer"),
                ("X-Frame-Options", "DENY"),
            ])
            return [body]

        query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=False)
        try:
            if path == "/api/v1/health":
                store.list_reports(limit=1)
                payload = {
                    "status": "ok",
                    "service": "omegaplus",
                    "database": "connected",
                    "timezone": "Africa/Lagos",
                    "checked_at_wat": datetime.now(_WAT).isoformat(),
                }
                return _json_response(start_response, "200 OK", payload)

            if path == "/api/v1/status":
                today = datetime.now(_WAT).date().isoformat()
                performance = store.performance(through_date_wat=today)
                reports = store.list_reports(limit=100)
                return _json_response(start_response, "200 OK", {
                    "service": "OMEGAPLUS Hybrid Multi-Market Engine",
                    "mode": "research",
                    "research_forecast_generation": "enabled",
                    "research_forecast_publication": "enabled",
                    "forecast_authorization": "research_only_enabled",
                    "production_forecasting": False,
                    "production_authorization": "not_granted",
                    "model_promotion": False,
                    "betting_automation": False,
                    "published_reports_visible": len(reports),
                    "performance_through_today_wat": performance,
                    "database": "connected",
                    "timezone": "Africa/Lagos",
                })

            if path == "/api/v1/reports":
                raw_limit = query.get("limit", ["20"])[0]
                try:
                    limit = int(raw_limit)
                except ValueError as exc:
                    raise ValueError("limit must be an integer from 1 to 100") from exc
                return _json_response(start_response, "200 OK", {
                    "reports": store.list_reports(limit=limit)
                })

            if path.startswith("/api/v1/reports/") and path.endswith("/performance"):
                report_id = path.removeprefix("/api/v1/reports/").removesuffix("/performance").strip("/")
                if not report_id or "/" in report_id:
                    return _json_response(start_response, "404 Not Found", {"error": "not_found"})
                snapshot = PerformanceSnapshotService(store).for_report(report_id)
                return _json_response(start_response, "200 OK", snapshot)

            if path.startswith("/api/v1/reports/"):
                report_id = path.removeprefix("/api/v1/reports/")
                if not report_id or "/" in report_id:
                    return _json_response(start_response, "404 Not Found", {"error": "not_found"})
                return _json_response(start_response, "200 OK", store.report_history(report_id))

            if path == "/api/v1/performance":
                date_value = query.get("date", [None])[0]
                through_value = query.get("through", [None])[0]
                if date_value and through_value:
                    raise ValueError("provide either date or through, not both")
                if date_value:
                    result = store.performance(report_date_wat=date_value)
                else:
                    result = store.performance(
                        through_date_wat=through_value or datetime.now(_WAT).date().isoformat()
                    )
                return _json_response(start_response, "200 OK", result)

            return _json_response(start_response, "404 Not Found", {"error": "not_found"})
        except KeyError as exc:
            return _json_response(start_response, "404 Not Found", {
                "error": "record_not_found", "message": str(exc)
            })
        except ValueError as exc:
            return _json_response(start_response, "400 Bad Request", {
                "error": "invalid_request", "message": str(exc)
            })
        except (OSError, RuntimeError, sqlite3.DatabaseError):
            return _json_response(start_response, "503 Service Unavailable", {
                "error": "service_unavailable"
            })

    return application


class ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    """Serve concurrent read-only requests during private QA."""

    daemon_threads = True


def main() -> None:
    host = os.environ.get("OMEGAPLUS_HOST", "127.0.0.1")
    port = int(os.environ.get("OMEGAPLUS_PORT", os.environ.get("PORT", "8080")))
    app = create_application()
    with make_server(host, port, app, server_class=ThreadingWSGIServer) as server:
        print(f"OMEGAPLUS read-only application listening on http://{host}:{port}")
        server.serve_forever()


if __name__ == "__main__":
    main()

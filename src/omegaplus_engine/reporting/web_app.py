"""Read-only WSGI application for the OMEGAPLUS research ledger.

Forecast generation and settlement are deliberately not exposed over HTTP.
"""
from __future__ import annotations

import base64
import binascii
import json
import os
from pathlib import Path
import secrets
import sqlite3
from socketserver import ThreadingMixIn
from urllib.parse import parse_qs
from wsgiref.simple_server import WSGIServer, make_server

from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger
from omegaplus_engine.reporting.performance_snapshot import PerformanceSnapshotService


def _json_bytes(payload: dict) -> bytes:
    return json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8")


class LedgerReadApplication:
    """Small authenticated read-only API and static app shell."""

    def __init__(
        self,
        ledger: PredictionPerformanceLedger,
        *,
        username: str,
        password: str,
        static_dir: str | Path | None = None,
    ) -> None:
        if not username or not password:
            raise ValueError("access username and password are required")
        self.ledger = ledger
        self.performance = PerformanceSnapshotService(ledger)
        self.username = username
        self.password = password
        self.static_dir = Path(static_dir or Path.cwd() / "app-prototype").resolve()

    def _authorized(self, environ: dict) -> bool:
        header = environ.get("HTTP_AUTHORIZATION", "")
        scheme, _, token = header.partition(" ")
        if scheme.lower() != "basic" or not token:
            return False
        try:
            decoded = base64.b64decode(token, validate=True).decode("utf-8")
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return False
        supplied_user, separator, supplied_password = decoded.partition(":")
        if not separator:
            return False
        return (
            secrets.compare_digest(supplied_user, self.username)
            and secrets.compare_digest(supplied_password, self.password)
        )

    @staticmethod
    def _response(start_response, status: str, body: bytes, content_type: str = "application/json; charset=utf-8", extra_headers=None):
        headers = [
            ("Content-Type", content_type),
            ("Content-Length", str(len(body))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("Referrer-Policy", "no-referrer"),
            ("Content-Security-Policy", "default-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'"),
        ]
        headers.extend(extra_headers or [])
        start_response(status, headers)
        return [body]

    def __call__(self, environ, start_response):
        method = environ.get("REQUEST_METHOD", "GET").upper()
        path = environ.get("PATH_INFO", "/")
        if method != "GET":
            return self._response(start_response, "405 Method Not Allowed", _json_bytes({"error": "method_not_allowed"}), extra_headers=[("Allow", "GET")])

        if path == "/api/v1/health":
            return self._response(start_response, "200 OK", _json_bytes({"status": "ok", "service": "omegaplus-hybrid-engine"}))

        if not self._authorized(environ):
            return self._response(
                start_response,
                "401 Unauthorized",
                _json_bytes({"error": "authentication_required"}),
                extra_headers=[("WWW-Authenticate", 'Basic realm="OMEGAPLUS Research", charset="UTF-8"')],
            )

        try:
            if path == "/api/v1/status":
                return self._response(start_response, "200 OK", _json_bytes({
                    "service": "omegaplus-hybrid-engine",
                    "mode": "research_only",
                    "forecast_generation_enabled": False,
                    "settlement_writes_enabled": False,
                    "market_allowlist": ["over_2_5"],
                    "ledger": "append_only_sqlite",
                }))
            if path == "/api/v1/reports":
                query = parse_qs(environ.get("QUERY_STRING", ""), strict_parsing=False)
                raw_limit = query.get("limit", ["50"])[0]
                try:
                    limit = int(raw_limit)
                except (TypeError, ValueError):
                    return self._response(start_response, "400 Bad Request", _json_bytes({"error": "invalid_limit"}))
                if not 1 <= limit <= 100:
                    return self._response(start_response, "400 Bad Request", _json_bytes({"error": "limit_out_of_range", "min": 1, "max": 100}))
                return self._response(start_response, "200 OK", _json_bytes({"reports": self.ledger.list_reports(limit=limit)}))
            if path.startswith("/api/v1/reports/"):
                report_id = path.removeprefix("/api/v1/reports/")
                if not report_id or "/" in report_id:
                    return self._response(start_response, "404 Not Found", _json_bytes({"error": "not_found"}))
                try:
                    report = self.ledger.report_history(report_id)
                except KeyError:
                    return self._response(start_response, "404 Not Found", _json_bytes({"error": "report_not_found"}))
                return self._response(start_response, "200 OK", _json_bytes(report))
            if path == "/api/v1/performance":
                query = parse_qs(environ.get("QUERY_STRING", ""), strict_parsing=False)
                day = query.get("date", [None])[0]
                through = query.get("through", [None])[0]
                if (day is None) == (through is None):
                    return self._response(start_response, "400 Bad Request", _json_bytes({"error": "provide_exactly_one_of_date_or_through"}))
                try:
                    payload = self.performance.for_date(day) if day is not None else {
                        "report_date_wat": through,
                        "timezone": "Africa/Lagos",
                        "daily": None,
                        "cumulative": self.ledger.performance(through_date_wat=through),
                        "report_history": None,
                        "accuracy_definition": "wins / (wins + losses); pending excluded; void reported separately",
                        "status": "ledger_derived",
                    }
                except ValueError as exc:
                    return self._response(start_response, "400 Bad Request", _json_bytes({"error": "invalid_date", "detail": str(exc)}))
                return self._response(start_response, "200 OK", _json_bytes(payload))
            if path == "/" or path in {"/index.html", "/styles.css", "/app.js"}:
                filename = "index.html" if path == "/" else path.lstrip("/")
                candidate = (self.static_dir / filename).resolve()
                if candidate.parent != self.static_dir or not candidate.is_file():
                    return self._response(start_response, "404 Not Found", _json_bytes({"error": "asset_not_found"}))
                content_type = {
                    ".html": "text/html; charset=utf-8",
                    ".css": "text/css; charset=utf-8",
                    ".js": "text/javascript; charset=utf-8",
                }.get(candidate.suffix, "application/octet-stream")
                return self._response(start_response, "200 OK", candidate.read_bytes(), content_type)
            return self._response(start_response, "404 Not Found", _json_bytes({"error": "not_found"}))
        except (OSError, ValueError, sqlite3.Error):
            return self._response(start_response, "503 Service Unavailable", _json_bytes({"error": "ledger_unavailable"}))


class _ThreadingWSGIServer(ThreadingMixIn, WSGIServer):
    daemon_threads = True


def _is_loopback(host: str) -> bool:
    import ipaddress
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host.lower() == "localhost"


def main() -> int:
    host = os.environ.get("OMEGAPLUS_HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", os.environ.get("OMEGAPLUS_PORT", "8000")))
    username = os.environ.get("OMEGAPLUS_ACCESS_USER", "")
    password = os.environ.get("OMEGAPLUS_ACCESS_PASSWORD", "")
    database = os.environ.get("OMEGAPLUS_PERFORMANCE_DB", "./data/omegaplus-performance.sqlite")
    if not username or not password:
        raise SystemExit("OMEGAPLUS_ACCESS_USER and OMEGAPLUS_ACCESS_PASSWORD must be configured")
    if not _is_loopback(host) and (database == ":memory:" or not database.startswith("/var/data/")):
        raise SystemExit("Remote binding requires a persistent database under /var/data/")
    database_path = Path(database)
    if database != ":memory:":
        database_path.parent.mkdir(parents=True, exist_ok=True)
    ledger = PredictionPerformanceLedger(database)
    app = LedgerReadApplication(ledger, username=username, password=password)
    with make_server(host, port, app, server_class=_ThreadingWSGIServer) as server:
        print(f"OMEGAPLUS research read API listening on {host}:{port}")
        server.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

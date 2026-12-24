"""Minimal authenticated HTTP runtime for deployment smoke tests.

Prediction endpoints remain unavailable until independently validated models and
the prediction ledger are connected.
"""
from __future__ import annotations

import base64
import binascii
import hmac
import json
import os
import secrets
import sqlite3
from typing import Callable, Iterable, Mapping
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server

from omegaplus_engine.admin_console import render_competition_admin_console
from omegaplus_engine.data.competition_coverage_admin import CompetitionCoverageAdminService
from omegaplus_engine.data.competition_registry_store import CompetitionRegistryStore
from omegaplus_engine.operations.ingestion import IngestionEventStore
from omegaplus_engine.operations.incidents import IncidentEventStore
from omegaplus_engine.operations.result_poll_read_model import ResultPollReadStore


StartResponse = Callable[[str, list[tuple[str, str]]], object]
Environ = Mapping[str, object]

_SECURITY_HEADERS = [
    ("Cache-Control", "no-store"),
    ("X-Content-Type-Options", "nosniff"),
    ("X-Frame-Options", "DENY"),
    ("Referrer-Policy", "no-referrer"),
    ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
    ("Content-Security-Policy", "default-src 'none'; base-uri 'none'; frame-ancestors 'none'"),
]


def _json_response(
    start_response: StartResponse,
    status: str,
    payload: dict[str, object],
    extra_headers: list[tuple[str, str]] | None = None,
) -> list[bytes]:
    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    start_response(
        status,
        [
            ("Content-Type", "application/json; charset=utf-8"),
            ("Content-Length", str(len(body))),
            *_SECURITY_HEADERS,
            *(extra_headers or []),
        ],
    )
    return [body]


def _html_response(start_response: StartResponse, nonce: str) -> list[bytes]:
    body = render_competition_admin_console(nonce).encode("utf-8")
    headers = [
        ("Content-Type", "text/html; charset=utf-8"),
        ("Content-Length", str(len(body))),
        ("Cache-Control", "no-store"),
        ("X-Content-Type-Options", "nosniff"),
        ("X-Frame-Options", "DENY"),
        ("Referrer-Policy", "no-referrer"),
        ("Permissions-Policy", "camera=(), microphone=(), geolocation=()"),
        ("Content-Security-Policy",
         f"default-src 'none'; base-uri 'none'; frame-ancestors 'none'; "
         f"script-src 'nonce-{nonce}'; style-src 'nonce-{nonce}'; connect-src 'self'"),
    ]
    start_response("200 OK", headers)
    return [body]


def _authorized(environ: Environ, username: str, password: str) -> bool:
    header = str(environ.get("HTTP_AUTHORIZATION", ""))
    scheme, separator, token = header.partition(" ")
    if not separator or scheme.lower() != "basic" or not token:
        return False
    try:
        decoded = base64.b64decode(token, validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return False
    supplied_user, colon, supplied_password = decoded.partition(":")
    if not colon:
        return False
    return hmac.compare_digest(supplied_user, username) and hmac.compare_digest(
        supplied_password, password
    )


def create_app(
    environ: Mapping[str, str] | None = None,
) -> Callable[[Environ, StartResponse], Iterable[bytes]]:
    """Build the WSGI app from an explicit environment mapping."""
    settings = os.environ if environ is None else environ
    username = settings.get("OMEGAPLUS_ACCESS_USER", "")
    password = settings.get("OMEGAPLUS_ACCESS_PASSWORD", "")

    def app(wsgi_environ: Environ, start_response: StartResponse) -> Iterable[bytes]:
        method = str(wsgi_environ.get("REQUEST_METHOD", "GET")).upper()
        path = str(wsgi_environ.get("PATH_INFO", "/"))

        if method != "GET":
            return _json_response(
                start_response, "405 Method Not Allowed",
                {"error": "method_not_allowed"}, [("Allow", "GET")],
            )

        if path in {"/healthz", "/api/v1/health"}:
            return _json_response(
                start_response, "200 OK",
                {
                    "service": "omegaplus-hybrid-engine",
                    "status": "running",
                    "readiness": "not_ready",
                    "prediction_serving": False,
                },
            )

        if not username or not password:
            return _json_response(
                start_response, "503 Service Unavailable",
                {"error": "service_authentication_not_configured"},
            )

        if not _authorized(wsgi_environ, username, password):
            return _json_response(
                start_response, "401 Unauthorized",
                {"error": "unauthorized"},
                [("WWW-Authenticate", 'Basic realm="OMEGAPLUS API", charset="UTF-8"')],
            )

        if path == "/admin/competition-coverage":
            return _html_response(start_response, secrets.token_urlsafe(24))

        if path == "/api/v1/admin/competition-registry-health":
            database = settings.get("OMEGAPLUS_COMPETITION_REGISTRY_DB", "")
            if not database:
                return _json_response(
                    start_response, "503 Service Unavailable",
                    {"error": "competition_registry_not_configured"},
                )
            try:
                store = CompetitionRegistryStore(database, read_only=True)
                try:
                    payload = store.health_report()
                finally:
                    store.close()
            except (OSError, sqlite3.Error):
                return _json_response(
                    start_response, "503 Service Unavailable",
                    {"error": "competition_registry_unavailable"},
                )
            return _json_response(start_response, "200 OK", payload)

        if path == "/api/v1/admin/competition-coverage":
            database = settings.get("OMEGAPLUS_COMPETITION_REGISTRY_DB", "")
            if not database:
                return _json_response(
                    start_response, "503 Service Unavailable",
                    {"error": "competition_registry_not_configured"},
                )
            try:
                query = parse_qs(
                    str(wsgi_environ.get("QUERY_STRING", "")),
                    keep_blank_values=True,
                    strict_parsing=True,
                )
                allowed = {"sport_id", "country_code", "gender", "age_group",
                           "coverage_level", "limit", "offset"}
                if set(query) - allowed or any(len(values) != 1 for values in query.values()):
                    raise ValueError("unsupported or repeated query parameter")
                filters = {
                    key: query[key][0]
                    for key in ("sport_id", "country_code", "gender", "age_group", "coverage_level")
                    if key in query
                }
                if any(not value.strip() for value in filters.values()):
                    raise ValueError("filter values must be non-empty")
                limit = int(query.get("limit", ["100"])[0])
                offset = int(query.get("offset", ["0"])[0])
                store = CompetitionRegistryStore(database, read_only=True)
                try:
                    payload = CompetitionCoverageAdminService(store).snapshot(
                        **filters, limit=limit, offset=offset
                    )
                finally:
                    store.close()
            except (ValueError, TypeError):
                return _json_response(
                    start_response, "400 Bad Request",
                    {"error": "invalid_competition_coverage_query"},
                )
            except (OSError, sqlite3.Error):
                return _json_response(
                    start_response, "503 Service Unavailable",
                    {"error": "competition_registry_unavailable"},
                )
            return _json_response(start_response, "200 OK", payload)

        if path == "/api/v1/admin/ingestion-runs":
            database = settings.get("OMEGAPLUS_INGESTION_EVENTS_DB", "")
            if not database:
                return _json_response(
                    start_response, "503 Service Unavailable",
                    {"error": "ingestion_event_store_not_configured"},
                )
            try:
                query = parse_qs(
                    str(wsgi_environ.get("QUERY_STRING", "")),
                    keep_blank_values=True,
                    strict_parsing=True,
                )
                allowed = {"run_id", "sport_id", "source", "limit", "offset", "freshness_threshold_seconds"}
                if set(query) - allowed or any(len(values) != 1 for values in query.values()):
                    raise ValueError("unsupported or repeated query parameter")
                if any(not values[0].strip() for values in query.values()):
                    raise ValueError("query values must be non-empty")
                freshness_threshold = int(query.get("freshness_threshold_seconds", ["900"])[0])
                if freshness_threshold <= 0:
                    raise ValueError("freshness threshold must be positive")
                store = IngestionEventStore(database, read_only=True)
                try:
                    if "run_id" in query:
                        if set(query) - {"run_id", "freshness_threshold_seconds"}:
                            raise ValueError("run_id cannot be combined with list filters")
                        payload = store.get_run(query["run_id"][0], freshness_threshold_seconds=freshness_threshold)
                        if payload is None:
                            return _json_response(
                                start_response, "404 Not Found",
                                {"error": "ingestion_run_not_found"},
                            )
                    else:
                        limit = int(query.get("limit", ["100"])[0])
                        offset = int(query.get("offset", ["0"])[0])
                        payload = store.list_runs(
                            sport_id=query.get("sport_id", [None])[0],
                            source=query.get("source", [None])[0],
                            limit=limit,
                            offset=offset,
                            freshness_threshold_seconds=freshness_threshold,
                        )
                finally:
                    store.close()
            except (ValueError, TypeError):
                return _json_response(
                    start_response, "400 Bad Request",
                    {"error": "invalid_ingestion_runs_query"},
                )
            except (OSError, sqlite3.Error):
                return _json_response(
                    start_response, "503 Service Unavailable",
                    {"error": "ingestion_event_store_unavailable"},
                )
            return _json_response(start_response, "200 OK", payload)


        if path == "/api/v1/admin/result-poll-attempts":
            database = settings.get("OMEGAPLUS_RESULT_POLL_LEDGER_DB", "")
            if not database:
                return _json_response(
                    start_response, "503 Service Unavailable",
                    {"error": "result_poll_ledger_not_configured"},
                )
            try:
                query = parse_qs(
                    str(wsgi_environ.get("QUERY_STRING", "")),
                    keep_blank_values=True,
                    strict_parsing=True,
                )
                allowed = {
                    "provider_id", "provider_fixture_id", "canonical_fixture_id",
                    "result_state", "collection_kind", "limit", "offset",
                }
                if set(query) - allowed or any(len(values) != 1 for values in query.values()):
                    raise ValueError("unsupported or repeated query parameter")
                if any(not values[0].strip() for values in query.values()):
                    raise ValueError("query values must be non-empty")
                if "provider_fixture_id" in query and "provider_id" not in query:
                    raise ValueError("provider_fixture_id requires provider_id")
                filters = {
                    key: query[key][0]
                    for key in (
                        "provider_id", "provider_fixture_id", "canonical_fixture_id",
                        "result_state", "collection_kind",
                    )
                    if key in query
                }
                limit = int(query.get("limit", ["50"])[0])
                offset = int(query.get("offset", ["0"])[0])
                store = ResultPollReadStore(database)
                try:
                    payload = store.snapshot(**filters, limit=limit, offset=offset)
                finally:
                    store.close()
            except (ValueError, TypeError):
                return _json_response(
                    start_response, "400 Bad Request",
                    {"error": "invalid_result_poll_query"},
                )
            except (OSError, sqlite3.Error):
                return _json_response(
                    start_response, "503 Service Unavailable",
                    {"error": "result_poll_ledger_unavailable"},
                )
            return _json_response(start_response, "200 OK", payload)

        if path == "/api/v1/admin/incidents":
            database = settings.get("OMEGAPLUS_INCIDENT_EVENTS_DB", "")
            if not database:
                return _json_response(
                    start_response, "503 Service Unavailable",
                    {"error": "incident_event_store_not_configured"},
                )
            try:
                query = parse_qs(
                    str(wsgi_environ.get("QUERY_STRING", "")),
                    keep_blank_values=True,
                    strict_parsing=True,
                )
                allowed = {
                    "incident_id", "status", "severity", "category", "source",
                    "limit", "offset",
                }
                if set(query) - allowed or any(len(values) != 1 for values in query.values()):
                    raise ValueError("unsupported or repeated query parameter")
                if any(not values[0].strip() for values in query.values()):
                    raise ValueError("query values must be non-empty")
                store = IncidentEventStore(database, read_only=True)
                try:
                    if "incident_id" in query:
                        if set(query) != {"incident_id"}:
                            raise ValueError("incident_id cannot be combined with list filters")
                        payload = store.get_incident(query["incident_id"][0])
                        if payload is None:
                            return _json_response(
                                start_response, "404 Not Found",
                                {"error": "incident_not_found"},
                            )
                        poll_database = settings.get("OMEGAPLUS_RESULT_POLL_LEDGER_DB", "")
                        ingestion_database = settings.get("OMEGAPLUS_INGESTION_EVENTS_DB", "")
                        poll_store = None
                        ingestion_store = None
                        poll_store_error = None
                        ingestion_store_error = None
                        references = [
                            reference
                            for event in payload.get("events", [])
                            for reference in event.get("evidence_refs", [])
                        ]
                        if poll_database and any(ref.startswith("result-poll:") for ref in references):
                            try:
                                poll_store = ResultPollReadStore(poll_database)
                            except (OSError, sqlite3.Error, ValueError) as exc:
                                poll_store_error = exc
                        if ingestion_database and any(ref.startswith("ingestion-event:") for ref in references):
                            try:
                                ingestion_store = IngestionEventStore(ingestion_database, read_only=True)
                            except (OSError, sqlite3.Error, ValueError) as exc:
                                ingestion_store_error = exc
                        try:
                            for event in payload.get("events", []):
                                links = []
                                for reference in event.get("evidence_refs", []):
                                    prefix, separator, evidence_id = reference.partition(":")
                                    if not separator or not evidence_id or prefix not in {
                                        "result-poll", "ingestion-event"
                                    }:
                                        links.append({
                                            "reference": reference,
                                            "source": "unsupported",
                                            "status": "unresolved",
                                            "evidence": None,
                                        })
                                        continue
                                    if prefix == "result-poll":
                                        configured = bool(poll_database)
                                        evidence_store = poll_store
                                        store_error = poll_store_error
                                        source = "result_poll"
                                        lookup = lambda: evidence_store.get_attempt(evidence_id)
                                    else:
                                        configured = bool(ingestion_database)
                                        evidence_store = ingestion_store
                                        store_error = ingestion_store_error
                                        source = "ingestion_event"
                                        lookup = lambda: evidence_store.get_event(evidence_id)
                                    if not configured:
                                        links.append({
                                            "reference": reference, "source": source,
                                            "status": "source_not_configured", "evidence": None,
                                        })
                                    elif store_error is not None or evidence_store is None:
                                        links.append({
                                            "reference": reference, "source": source,
                                            "status": "source_unavailable", "evidence": None,
                                        })
                                    else:
                                        try:
                                            evidence = lookup()
                                        except (OSError, sqlite3.Error, ValueError):
                                            links.append({
                                                "reference": reference, "source": source,
                                                "status": "source_unavailable", "evidence": None,
                                            })
                                        else:
                                            links.append({
                                                "reference": reference, "source": source,
                                                "status": "resolved" if evidence is not None else "not_found",
                                                "evidence": evidence,
                                            })
                                event["evidence_links"] = links
                        finally:
                            if poll_store is not None:
                                poll_store.close()
                            if ingestion_store is not None:
                                ingestion_store.close()
                    else:
                        limit = int(query.get("limit", ["50"])[0])
                        offset = int(query.get("offset", ["0"])[0])
                        payload = store.list_incidents(
                            status=query.get("status", [None])[0],
                            severity=query.get("severity", [None])[0],
                            category=query.get("category", [None])[0],
                            source=query.get("source", [None])[0],
                            limit=limit,
                            offset=offset,
                        )
                finally:
                    store.close()
            except (ValueError, TypeError):
                return _json_response(
                    start_response, "400 Bad Request",
                    {"error": "invalid_incidents_query"},
                )
            except (OSError, sqlite3.Error):
                return _json_response(
                    start_response, "503 Service Unavailable",
                    {"error": "incident_event_store_unavailable"},
                )
            return _json_response(start_response, "200 OK", payload)

        if path == "/api/v1/predictions":
            return _json_response(
                start_response, "503 Service Unavailable",
                {
                    "error": "prediction_serving_not_enabled",
                    "detail": "No market model has passed the release gates.",
                },
            )

        return _json_response(start_response, "404 Not Found", {"error": "not_found"})

    return app


def _validate_service_credentials(username: str, password: str) -> None:
    """Reject missing or trivially short service credentials before binding."""
    if not isinstance(username, str) or not 2 <= len(username) <= 64:
        raise SystemExit("OMEGAPLUS_ACCESS_USER must contain 2 to 64 characters.")
    if not isinstance(password, str) or not 14 <= len(password) <= 1024:
        raise SystemExit("OMEGAPLUS_ACCESS_PASSWORD must contain 14 to 1024 characters.")


def main() -> int:
    host = os.environ.get("OMEGAPLUS_HOST", "0.0.0.0")
    port_text = os.environ.get("PORT", "8000")
    username = os.environ.get("OMEGAPLUS_ACCESS_USER", "")
    password = os.environ.get("OMEGAPLUS_ACCESS_PASSWORD", "")
    _validate_service_credentials(username, password)
    try:
        port = int(port_text)
    except ValueError as exc:
        raise SystemExit("PORT must be an integer.") from exc
    if not 1 <= port <= 65535:
        raise SystemExit("PORT must be between 1 and 65535.")

    with make_server(host, port, create_app()) as server:
        print(f"OMEGAPLUS API listening on {host}:{port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

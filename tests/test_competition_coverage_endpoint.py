import base64
import json
import re
from datetime import datetime, timezone

from omegaplus_engine.admin_console import render_competition_admin_console

from omegaplus_engine.data.competition_registry_store import CompetitionRegistryStore
from omegaplus_engine.data.global_competition_registry import (
    CompetitionCoverageEvidence,
    CompetitionIdentity,
    ProviderCompetitionReference,
)
from omegaplus_engine.serve import create_app


def _seed(path):
    store = CompetitionRegistryStore(path)
    ref = ProviderCompetitionReference(
        "catalogue", "premier", datetime(2026, 1, 1, tzinfo=timezone.utc)
    )
    item = CompetitionIdentity(
        competition_id="eng.premier",
        sport_id="football",
        name="Premier League",
        competition_type="league",
        scope="domestic",
        country_code="GB",
        country_name="United Kingdom",
        provider_references=(ref,),
        coverage=CompetitionCoverageEvidence(provider_references=(ref,)),
    )
    store.register(item)
    store.close()


def _request(app, *, path, query="", authorization=None):
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": path,
        "QUERY_STRING": query,
    }
    if authorization is not None:
        environ["HTTP_AUTHORIZATION"] = authorization
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(app(environ, start_response))
    return captured["status"], captured["headers"], json.loads(body)


def _auth():
    token = base64.b64encode(b"admin:long-test-password-123").decode("ascii")
    return f"Basic {token}"


def test_competition_coverage_endpoint_requires_authentication(tmp_path):
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_COMPETITION_REGISTRY_DB": str(tmp_path / "registry.sqlite"),
    })

    status, headers, body = _request(
        app, path="/api/v1/admin/competition-coverage"
    )

    assert status == "401 Unauthorized"
    assert body == {"error": "unauthorized"}
    assert "WWW-Authenticate" in headers


def test_competition_coverage_endpoint_returns_filtered_page(tmp_path):
    database = tmp_path / "registry.sqlite"
    _seed(database)
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_COMPETITION_REGISTRY_DB": str(database),
    })

    status, headers, body = _request(
        app,
        path="/api/v1/admin/competition-coverage",
        query="sport_id=football&country_code=GB&limit=1&offset=0",
        authorization=_auth(),
    )

    assert status == "200 OK"
    assert headers["Cache-Control"] == "no-store"
    assert body["total_competitions"] == 1
    assert body["returned_competitions"] == 1
    assert body["competitions"][0]["competition_id"] == "eng.premier"


def test_competition_coverage_endpoint_rejects_invalid_query(tmp_path):
    database = tmp_path / "registry.sqlite"
    _seed(database)
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_COMPETITION_REGISTRY_DB": str(database),
    })

    status, _, body = _request(
        app,
        path="/api/v1/admin/competition-coverage",
        query="limit=1000",
        authorization=_auth(),
    )

    assert status == "400 Bad Request"
    assert body == {"error": "invalid_competition_coverage_query"}


def test_competition_coverage_endpoint_does_not_create_unconfigured_registry():
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
    })

    status, _, body = _request(
        app,
        path="/api/v1/admin/competition-coverage",
        authorization=_auth(),
    )

    assert status == "503 Service Unavailable"
    assert body == {"error": "competition_registry_not_configured"}

def test_competition_coverage_endpoint_rejects_unknown_repeated_and_blank_filters(tmp_path):
    database = tmp_path / "registry.sqlite"
    _seed(database)
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_COMPETITION_REGISTRY_DB": str(database),
    })

    for query in (
        "unknown=value",
        "sport_id=football&sport_id=basketball",
        "country_code=%20",
    ):
        status, _, body = _request(
            app,
            path="/api/v1/admin/competition-coverage",
            query=query,
            authorization=_auth(),
        )
        assert status == "400 Bad Request"
        assert body == {"error": "invalid_competition_coverage_query"}


def test_admin_console_requires_authentication():
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
    })
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(app({
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/admin/competition-coverage",
    }, start_response))

    assert captured["status"] == "401 Unauthorized"
    assert b"Competition coverage" not in body


def test_admin_console_renders_nonce_protected_ui_and_same_origin_api():
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
    })
    captured = {}

    def start_response(status, headers):
        captured["status"] = status
        captured["headers"] = dict(headers)

    body = b"".join(app({
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/admin/competition-coverage",
        "HTTP_AUTHORIZATION": _auth(),
    }, start_response))
    html = body.decode("utf-8")
    csp = captured["headers"]["Content-Security-Policy"]

    assert captured["status"] == "200 OK"
    assert captured["headers"]["Content-Type"] == "text/html; charset=utf-8"
    assert captured["headers"]["Cache-Control"] == "no-store"
    assert "Competition coverage" in html
    assert "/api/v1/admin/competition-coverage?" in html
    assert "/api/v1/admin/competition-registry-health" in html
    assert "/api/v1/admin/ingestion-runs?" in html
    assert "/api/v1/admin/result-poll-attempts?" in html
    assert "Result-poll evidence ledger" in html
    assert "poll-state" in html
    assert "poll-interval" in html
    assert "Logical attempt key" in html
    assert "Invalid or unapproved provenance" in html
    assert "item.raw_payload||" not in html
    assert "first observed completed response is only an upper bound" in html
    assert "Fixture ingestion runs" in html
    assert "ingestion-rows" in html
    assert "persisted ingestion events only" in html
    assert "Registry storage diagnostics" in html
    assert "script-src 'nonce-" in csp
    assert "style-src 'nonce-" in csp
    assert "connect-src 'self'" in csp
    assert "unsafe-inline" not in csp


def test_admin_console_uses_matching_fresh_nonce_for_each_response():
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
    })

    responses = []
    for _ in range(2):
        captured = {}

        def start_response(status, headers):
            captured["status"] = status
            captured["headers"] = dict(headers)

        body = b"".join(app({
            "REQUEST_METHOD": "GET",
            "PATH_INFO": "/admin/competition-coverage",
            "HTTP_AUTHORIZATION": _auth(),
        }, start_response)).decode("utf-8")
        responses.append((captured, body))

    nonces = []
    for captured, html in responses:
        csp = captured["headers"]["Content-Security-Policy"]
        script_nonces = re.findall(r'<script nonce="([^"]+)"', html)
        style_nonces = re.findall(r'<style nonce="([^"]+)"', html)
        csp_nonces = re.findall(r"'nonce-([^']+)'", csp)

        assert captured["status"] == "200 OK"
        assert len(script_nonces) == 1
        assert len(style_nonces) == 1
        assert len(csp_nonces) == 2
        assert script_nonces[0] == style_nonces[0] == csp_nonces[0] == csp_nonces[1]
        nonces.append(script_nonces[0])

    assert nonces[0] != nonces[1]


def test_competition_coverage_endpoint_does_not_create_configured_missing_database(tmp_path):
    database = tmp_path / "configured-but-missing.sqlite"
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_COMPETITION_REGISTRY_DB": str(database),
    })

    status, _, body = _request(
        app,
        path="/api/v1/admin/competition-coverage",
        authorization=_auth(),
    )

    assert status == "503 Service Unavailable"
    assert body == {"error": "competition_registry_unavailable"}
    assert not database.exists()


def test_competition_coverage_endpoint_does_not_modify_registry_file(tmp_path):
    database = tmp_path / "registry.sqlite"
    _seed(database)
    before = database.read_bytes()
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_COMPETITION_REGISTRY_DB": str(database),
    })

    status, _, body = _request(
        app,
        path="/api/v1/admin/competition-coverage",
        query="sport_id=football",
        authorization=_auth(),
    )

    assert status == "200 OK"
    assert body["total_competitions"] == 1
    assert database.read_bytes() == before


def test_registry_health_endpoint_requires_authentication(tmp_path):
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_COMPETITION_REGISTRY_DB": str(tmp_path / "registry.sqlite"),
    })

    status, _, body = _request(
        app, path="/api/v1/admin/competition-registry-health"
    )

    assert status == "401 Unauthorized"
    assert body == {"error": "unauthorized"}


def test_registry_health_endpoint_reports_read_only_store_diagnostics(tmp_path):
    database = tmp_path / "registry.sqlite"
    _seed(database)
    before = database.read_bytes()
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_COMPETITION_REGISTRY_DB": str(database),
    })

    status, headers, body = _request(
        app,
        path="/api/v1/admin/competition-registry-health",
        authorization=_auth(),
    )

    assert status == "200 OK"
    assert headers["Cache-Control"] == "no-store"
    assert body["status"] == "healthy"
    assert body["checks"]["quick_check_ok"] is True
    assert body["checks"]["foreign_keys_enabled"] is True
    assert body["interpretation"] == (
        "sqlite_store_diagnostics_only_not_production_readiness"
    )
    assert database.read_bytes() == before


def test_registry_health_endpoint_does_not_create_missing_database(tmp_path):
    database = tmp_path / "missing.sqlite"
    app = create_app({
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_COMPETITION_REGISTRY_DB": str(database),
    })

    status, _, body = _request(
        app,
        path="/api/v1/admin/competition-registry-health",
        authorization=_auth(),
    )

    assert status == "503 Service Unavailable"
    assert body == {"error": "competition_registry_unavailable"}
    assert not database.exists()



def test_admin_console_exposes_result_poll_evidence_panel_and_interpretation_boundary():
    html = render_competition_admin_console("test-nonce")
    assert "Result-poll evidence ledger" in html
    assert 'id="poll-provider"' in html
    assert 'id="poll-fixture"' in html
    assert 'id="poll-canonical"' in html
    assert 'id="poll-state"' in html
    assert 'id="poll-kind"' in html
    assert 'id="poll-rows"' in html
    assert 'credentials:"same-origin"' in html
    assert "provider publication time" in html
    assert "Historical backfill records are not used" in html
    assert "No authoritative result-poll evidence is currently available." in html


def test_admin_console_exposes_ingestion_activity_freshness_columns_and_threshold():
    html = render_competition_admin_console("test-nonce")
    assert "Activity freshness" in html
    assert "Age (s)" in html
    assert 'freshness_threshold_seconds:"900"' in html
    assert 'item.activity_freshness||"unknown"' in html
    assert "event recency only" in html
    assert r';\n    if(i===5)' not in html
    assert '<td colspan="13" class="muted">Waiting for ingestion event store…</td>' in html



def test_result_poll_table_empty_states_span_all_fourteen_columns():
    html = render_competition_admin_console("test-nonce")
    poll_section = html.split('<section class="panel" aria-label="Result-poll evidence">', 1)[1]
    poll_section = poll_section.split(
        '<section class="panel" aria-label="Source freshness policies">', 1
    )[0]

    assert poll_section.count("<th>") == 14
    assert '<td colspan="14" class="muted">Waiting for result-poll evidence store…</td>' in poll_section
    assert 'td.colSpan=14;td.className="muted";td.textContent="No persisted result-poll attempts match these filters."' in html
    assert 'td.colSpan=14;td.className="muted";td.textContent="No authoritative result-poll evidence is currently available."' in html


def test_admin_console_renders_source_freshness_policy_panel():
    html = render_competition_admin_console("policy-nonce")
    assert 'aria-label="Source freshness policies"' in html
    assert 'id="policy-source"' in html
    assert 'id="policy-operation"' in html
    assert 'id="policy-rows"' in html
    assert 'id="policy-prev"' in html
    assert 'id="policy-next"' in html
    assert 'nonce="policy-nonce"' in html
    assert 'fetch("/api/v1/admin/freshness-policies?' in html
    assert "No matching policy means no fallback threshold." in html
    assert "not independently authenticated or verified" in html
    assert "Declared status" in html
    assert "provisional" in html and "approved" in html


def test_admin_console_freshness_policy_table_uses_text_content():
    html = render_competition_admin_console("policy-nonce")
    policy_script = html.split('async function loadPolicies()', 1)[1]
    policy_script = policy_script.split('async function load()', 1)[0]
    assert 'td.textContent=String(values[i]??"—")' in policy_script
    assert "innerHTML" not in policy_script
    assert "document.createElement" in policy_script


def test_admin_console_renders_provider_access_evidence_panel():
    html = render_competition_admin_console("access-nonce")
    assert 'aria-label="Provider account access evidence"' in html
    assert 'id="access-provider"' in html
    assert 'id="access-account"' in html
    assert 'id="access-capability"' in html
    assert 'id="access-status"' in html
    assert 'id="access-rows"' in html
    assert 'fetch("/api/v1/admin/provider-access-evidence?' in html
    assert "does not establish data licensing" in html
    assert "Do not store credentials" in html


def test_admin_console_provider_access_table_uses_text_content():
    html = render_competition_admin_console("access-nonce")
    access_script = html.split('async function loadProviderAccess()', 1)[1]
    access_script = access_script.split('async function loadPolicies()', 1)[0]
    assert 'td.textContent=String(values[i]??"—")' in access_script
    assert "innerHTML" not in access_script


def test_admin_console_renders_provider_polling_state_panel():
    html = render_competition_admin_console("polling-nonce")
    assert 'aria-label="Provider polling lease and scheduler state"' in html
    assert 'id="polling-state-provider"' in html
    assert 'id="polling-state-rows"' in html
    assert 'fetch("/api/v1/admin/provider-polling-state?' in html
    assert "not worker-process liveness or provider health" in html
    assert "never exposes lease tokens" in html


def test_admin_console_provider_polling_table_uses_text_content():
    html = render_competition_admin_console("polling-nonce")
    script = html.split('async function loadProviderPollingState()', 1)[1]
    script = script.split('async function load()', 1)[0]
    assert 'td.textContent=String(values[i]??"—")' in script
    assert "lease_token" not in script
    assert "innerHTML" not in script


def test_admin_console_renders_worker_process_heartbeat_panel():
    html = render_competition_admin_console("heartbeat-nonce")
    assert 'aria-label="Worker process heartbeats"' in html
    assert 'id="heartbeat-worker"' in html
    assert 'id="heartbeat-threshold"' in html
    assert 'id="heartbeat-rows"' in html
    assert 'fetch("/api/v1/admin/worker-heartbeats?' in html
    assert "does not prove the supervisor main loop is progressing" in html
    assert "does not prove child task completion" in html
    assert "not definitive proof that the process is dead" in html


def test_admin_console_worker_heartbeat_table_uses_text_content():
    html = render_competition_admin_console("heartbeat-nonce")
    script = html.split('async function loadWorkerHeartbeats()', 1)[1]
    script = script.split('async function load()', 1)[0]
    assert 'td.textContent=String(values[i]??"—")' in script
    assert "innerHTML" not in script

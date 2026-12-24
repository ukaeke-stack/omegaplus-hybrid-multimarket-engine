import base64
import json
import sqlite3
from datetime import datetime, timezone

from omegaplus_engine.operations.incidents import IncidentEvent, IncidentEventStore
from omegaplus_engine.operations.ingestion import IngestionEventStore, IngestionRunEvent
from omegaplus_engine.operations.result_poll_read_model import ResultPollReadStore
from omegaplus_engine.serve import create_app


def _poll_db(path):
    db = sqlite3.connect(path)
    db.execute("""
        CREATE TABLE result_poll_attempts (
            poll_id TEXT PRIMARY KEY,
            logical_attempt_key TEXT NOT NULL,
            provider_id TEXT NOT NULL,
            provider_fixture_id TEXT NOT NULL,
            canonical_fixture_id TEXT,
            request_started_at_utc TEXT NOT NULL,
            response_received_at_utc TEXT NOT NULL,
            ledger_append_started_at_utc TEXT NOT NULL,
            transport_elapsed_ns INTEGER,
            source_endpoint TEXT NOT NULL,
            http_status INTEGER,
            raw_payload_sha256 TEXT,
            result_state TEXT NOT NULL,
            provenance_json TEXT NOT NULL,
            collection_kind TEXT NOT NULL,
            error_code TEXT
        )
    """)
    db.execute("""
        INSERT INTO result_poll_attempts VALUES (
            'poll-123', 'attempt-123', 'provider-a', 'fixture-9', 'canonical-9',
            '2026-12-24T09:00:00Z', '2026-12-24T09:00:02Z',
            '2026-12-24T09:00:02.100Z', 2000000000, '/results', 200,
            'a' || substr('0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef', 1, 63),
            'completed', '{}', 'prospective', NULL
        )
    """)
    db.commit()
    db.close()


def _app(incident_path, poll_path=None):
    settings = {
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_INCIDENT_EVENTS_DB": str(incident_path),
    }
    if poll_path is not None:
        settings["OMEGAPLUS_RESULT_POLL_LEDGER_DB"] = str(poll_path)
    return create_app(settings)


def _request(app, query):
    token = base64.b64encode(b"admin:long-test-password-123").decode("ascii")
    environ = {
        "REQUEST_METHOD": "GET",
        "PATH_INFO": "/api/v1/admin/incidents",
        "QUERY_STRING": query,
        "HTTP_AUTHORIZATION": "Basic " + token,
    }
    captured = {}
    def start_response(status, headers):
        captured["status"] = status
    body = b"".join(app(environ, start_response))
    return captured["status"], json.loads(body)


def _seed_incident(path, refs):
    store = IncidentEventStore(path)
    store.append(IncidentEvent(
        event_id="event-1",
        incident_id="incident-1",
        event_type="opened",
        severity="high",
        category="result_poll",
        source="poll-monitor",
        scope={"provider_id": "provider-a"},
        actor="operator-1",
        summary="Result polling evidence needs investigation",
        occurred_at_utc=datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc),
        evidence_refs=tuple(refs),
    ))
    store.close()


def test_result_poll_read_store_resolves_exact_attempt_without_payload(tmp_path):
    path = tmp_path / "polls.sqlite"
    _poll_db(path)
    store = ResultPollReadStore(path)
    attempt = store.get_attempt("poll-123")
    assert attempt["poll_id"] == "poll-123"
    assert attempt["provider_fixture_id"] == "fixture-9"
    assert attempt["result_state"] == "completed"
    assert "raw_payload" not in attempt
    store.close()


def test_incident_detail_resolves_result_poll_evidence_reference(tmp_path):
    incident_path = tmp_path / "incidents.sqlite"
    poll_path = tmp_path / "polls.sqlite"
    _seed_incident(incident_path, ["result-poll:poll-123"])
    _poll_db(poll_path)

    status, body = _request(_app(incident_path, poll_path), "incident_id=incident-1")

    assert status == "200 OK"
    link = body["events"][0]["evidence_links"][0]
    assert link["reference"] == "result-poll:poll-123"
    assert link["source"] == "result_poll"
    assert link["status"] == "resolved"
    assert link["evidence"]["poll_id"] == "poll-123"
    assert link["evidence"]["raw_payload_sha256"]
    assert "raw_payload" not in link["evidence"]


def test_incident_detail_reports_missing_and_unconfigured_evidence(tmp_path):
    incident_path = tmp_path / "incidents.sqlite"
    _seed_incident(incident_path, ["result-poll:missing", "worker-event:42"])

    status, body = _request(_app(incident_path), "incident_id=incident-1")

    assert status == "200 OK"
    links = body["events"][0]["evidence_links"]
    assert links[0]["status"] == "source_not_configured"
    assert links[1]["source"] == "unsupported"
    assert links[1]["status"] == "unresolved"

def test_incident_detail_reports_missing_poll_and_incompatible_source(tmp_path):
    incident_path = tmp_path / "incidents.sqlite"
    poll_path = tmp_path / "incompatible.sqlite"
    _seed_incident(incident_path, ["result-poll:missing"])
    poll_path.write_text("not a sqlite database")

    status, body = _request(_app(incident_path, poll_path), "incident_id=incident-1")
    assert status == "200 OK"
    assert body["events"][0]["evidence_links"][0]["status"] == "source_unavailable"

    compatible_path = tmp_path / "polls.sqlite"
    _poll_db(compatible_path)
    status, body = _request(_app(incident_path, compatible_path), "incident_id=incident-1")
    assert status == "200 OK"
    assert body["events"][0]["evidence_links"][0]["status"] == "not_found"


def test_result_poll_read_store_rejects_invalid_poll_ids(tmp_path):
    path = tmp_path / "polls.sqlite"
    _poll_db(path)
    store = ResultPollReadStore(path)
    try:
        for invalid in ("", "   ", "x" * 257, None):
            try:
                store.get_attempt(invalid)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid poll ID must be rejected")
    finally:
        store.close()



def _seed_ingestion(path):
    store = IngestionEventStore(path)
    store.append(IngestionRunEvent(
        event_id="ingestion-event-1",
        run_id="ingestion-run-1",
        event_type="started",
        source="provider-a",
        scope={"sport_id": "football"},
        occurred_at_utc=datetime(2026, 12, 24, 9, 0, tzinfo=timezone.utc),
    ))
    store.close()


def test_incident_detail_resolves_exact_ingestion_event_reference(tmp_path):
    incident_path = tmp_path / "incidents.sqlite"
    ingestion_path = tmp_path / "ingestion.sqlite"
    _seed_incident(incident_path, ["ingestion-event:ingestion-event-1"])
    _seed_ingestion(ingestion_path)

    settings = {
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_INCIDENT_EVENTS_DB": str(incident_path),
        "OMEGAPLUS_INGESTION_EVENTS_DB": str(ingestion_path),
    }
    status, body = _request(create_app(settings), "incident_id=incident-1")

    assert status == "200 OK"
    link = body["events"][0]["evidence_links"][0]
    assert link["source"] == "ingestion_event"
    assert link["status"] == "resolved"
    assert link["evidence"]["event_id"] == "ingestion-event-1"
    assert link["evidence"]["run_id"] == "ingestion-run-1"
    assert "event_fingerprint" not in link["evidence"]


def test_ingestion_event_read_store_returns_only_exact_event_projection(tmp_path):
    path = tmp_path / "ingestion.sqlite"
    _seed_ingestion(path)
    store = IngestionEventStore(path, read_only=True)
    try:
        assert store.get_event("ingestion-event-1")["sequence"] == 1
        assert store.get_event("unknown-event") is None
        for invalid in ("", "  ", "x" * 257, None):
            try:
                store.get_event(invalid)
            except ValueError:
                pass
            else:
                raise AssertionError("invalid event ID must be rejected")
    finally:
        store.close()



def test_missing_configured_ingestion_database_is_not_created(tmp_path):
    incident_path = tmp_path / "incidents.sqlite"
    missing_ingestion_path = tmp_path / "missing-ingestion.sqlite"
    _seed_incident(incident_path, ["ingestion-event:ingestion-event-1"])
    settings = {
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_INCIDENT_EVENTS_DB": str(incident_path),
        "OMEGAPLUS_INGESTION_EVENTS_DB": str(missing_ingestion_path),
    }

    status, body = _request(create_app(settings), "incident_id=incident-1")

    assert status == "200 OK"
    link = body["events"][0]["evidence_links"][0]
    assert link["status"] == "source_unavailable"
    assert link["evidence"] is None
    assert not missing_ingestion_path.exists()


def test_ingestion_evidence_lookup_is_exact_and_does_not_expose_internal_fields(tmp_path):
    incident_path = tmp_path / "incidents.sqlite"
    ingestion_path = tmp_path / "ingestion.sqlite"
    _seed_incident(
        incident_path,
        ["ingestion-event:ingestion-event-1:unexpected-suffix"],
    )
    _seed_ingestion(ingestion_path)
    settings = {
        "OMEGAPLUS_ACCESS_USER": "admin",
        "OMEGAPLUS_ACCESS_PASSWORD": "long-test-password-123",
        "OMEGAPLUS_INCIDENT_EVENTS_DB": str(incident_path),
        "OMEGAPLUS_INGESTION_EVENTS_DB": str(ingestion_path),
    }

    status, body = _request(create_app(settings), "incident_id=incident-1")

    assert status == "200 OK"
    link = body["events"][0]["evidence_links"][0]
    assert link["status"] == "not_found"
    assert link["evidence"] is None

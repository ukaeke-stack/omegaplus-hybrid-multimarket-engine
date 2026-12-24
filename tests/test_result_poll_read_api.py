import base64
import json
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.operations.result_poll_read_model import ResultPollReadStore
from omegaplus_engine.serve import create_app


BASE = datetime(2026, 12, 24, 8, 0, tzinfo=timezone.utc)


def _seed(path):
    db = sqlite3.connect(path)
    db.executescript("""
    CREATE TABLE result_poll_attempts (
      poll_id TEXT PRIMARY KEY, logical_attempt_key TEXT, schema_version INTEGER NOT NULL,
      provider_id TEXT NOT NULL, provider_fixture_id TEXT NOT NULL,
      canonical_fixture_id TEXT, request_started_at_utc TEXT NOT NULL,
      response_received_at_utc TEXT NOT NULL, ledger_append_started_at_utc TEXT NOT NULL,
      transport_elapsed_ns INTEGER, source_endpoint TEXT NOT NULL, http_status INTEGER,
      raw_payload_sha256 TEXT, raw_payload BLOB, result_state TEXT NOT NULL,
      provenance_json TEXT NOT NULL, collection_kind TEXT NOT NULL, error_code TEXT
    );
    """)
    rows = [
      ("p1","provider-a","fixture-a","canonical-a",0,"not_settled","prospective"),
      ("p2","provider-a","fixture-a","canonical-a",60,"completed","prospective"),
      ("p3","provider-b","fixture-b","canonical-b",120,"poll_error","prospective"),
      ("p4","provider-a","fixture-a","canonical-a",180,"completed","historical_backfill"),
    ]
    for poll_id, provider, fixture, canonical, seconds, state, kind in rows:
        started = BASE + timedelta(seconds=seconds)
        received = started + timedelta(seconds=2)
        appended = received + timedelta(seconds=1)
        db.execute("""INSERT INTO result_poll_attempts (
          poll_id, logical_attempt_key, schema_version, provider_id, provider_fixture_id,
          canonical_fixture_id, request_started_at_utc, response_received_at_utc,
          ledger_append_started_at_utc, transport_elapsed_ns, source_endpoint,
          http_status, raw_payload_sha256, raw_payload, result_state, provenance_json,
          collection_kind, error_code
        ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
          (poll_id,None,3,provider,fixture,canonical,started.isoformat(),
           received.isoformat(),appended.isoformat(),1000000000,
           "https://provider.example/results",200,"abc123",b'{"body":"not exposed"}',
           state,'{"source":"test"}',kind,
           "transport_error" if state=="poll_error" else None))
    db.commit()
    db.close()


def _auth():
    token = base64.b64encode(b"admin:long-test-password-123").decode("ascii")
    return "Basic " + token


def _request(app, *, query="", authorization=None):
    environ = {"REQUEST_METHOD":"GET","PATH_INFO":"/api/v1/admin/result-poll-attempts",
               "QUERY_STRING":query}
    if authorization:
        environ["HTTP_AUTHORIZATION"] = authorization
    captured = {}
    def start_response(status, headers):
        captured["status"], captured["headers"] = status, dict(headers)
    body = b"".join(app(environ,start_response))
    return captured["status"], captured["headers"], json.loads(body)


def _app(path):
    return create_app({
      "OMEGAPLUS_ACCESS_USER":"admin",
      "OMEGAPLUS_ACCESS_PASSWORD":"long-test-password-123",
      "OMEGAPLUS_RESULT_POLL_LEDGER_DB":str(path),
    })


def test_result_poll_read_store_is_filtered_paginated_and_excludes_raw_payload(tmp_path):
    path=tmp_path/"polls.sqlite"
    _seed(path)
    store=ResultPollReadStore(path)
    result=store.snapshot(provider_id="provider-a",provider_fixture_id="fixture-a",
                          collection_kind="prospective",limit=1)
    store.close()
    assert result["total"] == 2
    assert result["returned"] == 1
    assert result["items"][0]["poll_id"] == "p1"
    assert "raw_payload" not in result["items"][0]
    assert "logical_attempt_key" in result["items"][0]
    assert result["availability_interval"]["first_completed_is_upper_bound"] is True
    assert result["availability_interval"]["interval_seconds"] == 60


def test_result_poll_read_store_validates_pagination_and_filters(tmp_path):
    path=tmp_path/"polls.sqlite"
    _seed(path)
    store=ResultPollReadStore(path)
    with pytest.raises(ValueError):
        store.snapshot(limit=201)
    with pytest.raises(ValueError):
        store.snapshot(result_state="invented")
    store.close()


def test_result_poll_read_store_does_not_create_missing_database(tmp_path):
    path=tmp_path/"missing.sqlite"
    with pytest.raises(FileNotFoundError):
        ResultPollReadStore(path)
    assert not path.exists()


def test_result_poll_endpoint_requires_authentication(tmp_path):
    path=tmp_path/"polls.sqlite"
    _seed(path)
    status,headers,body=_request(_app(path))
    assert status=="401 Unauthorized"
    assert body=={"error":"unauthorized"}
    assert "WWW-Authenticate" in headers


def test_result_poll_endpoint_returns_evidence_read_model(tmp_path):
    path=tmp_path/"polls.sqlite"
    _seed(path)
    status,headers,body=_request(
        _app(path),query="provider_id=provider-a&provider_fixture_id=fixture-a",
        authorization=_auth())
    assert status=="200 OK"
    assert headers["Cache-Control"]=="no-store"
    assert body["total"]==3
    assert body["availability_interval"]["first_completed_is_upper_bound"] is True
    assert all("raw_payload" not in item for item in body["items"])


def test_result_poll_endpoint_rejects_unknown_repeated_and_invalid_parameters(tmp_path):
    path=tmp_path/"polls.sqlite"
    _seed(path)
    for query in ("unexpected=x","limit=5&limit=10","provider_fixture_id=fixture-a","limit=0"):
        status,_,_=_request(_app(path),query=query,authorization=_auth())
        assert status=="400 Bad Request"


def test_result_poll_endpoint_missing_store_returns_503_without_creation(tmp_path):
    path=tmp_path/"missing.sqlite"
    status,_,body=_request(_app(path),authorization=_auth())
    assert status=="503 Service Unavailable"
    assert body["error"]=="result_poll_ledger_unavailable"
    assert not path.exists()


@pytest.mark.parametrize(
    "provenance_json",
    [
        '{"source":"test","authorization":"Bearer secret"}',
        '{"source":"' + ("x" * 300) + '"}',
        '{"source":"' + ("x" * 2100) + '"}',
        '["not","an","object"]',
    ],
)
def test_result_poll_read_model_rejects_unapproved_or_oversized_provenance(
    tmp_path, provenance_json
):
    path = tmp_path / "polls.sqlite"
    _seed(path)
    db = sqlite3.connect(path)
    db.execute(
        "UPDATE result_poll_attempts SET provenance_json=? WHERE poll_id='p1'",
        (provenance_json,),
    )
    db.commit()
    db.close()

    store = ResultPollReadStore(path)
    try:
        item = store.snapshot(limit=1)["items"][0]
    finally:
        store.close()

    assert item["provenance"] is None
    assert item["provenance_valid"] is False


def test_result_poll_read_model_keeps_only_bounded_allowlisted_provenance(tmp_path):
    path = tmp_path / "polls.sqlite"
    _seed(path)
    db = sqlite3.connect(path)
    db.execute(
        "UPDATE result_poll_attempts SET provenance_json=? WHERE poll_id='p1'",
        ('{"adapter":"api-football-fixture-poller-v1","transport":"urllib"}',),
    )
    db.commit()
    db.close()

    store = ResultPollReadStore(path)
    try:
        item = store.snapshot(limit=1)["items"][0]
    finally:
        store.close()

    assert item["provenance"] == {
        "adapter": "api-football-fixture-poller-v1",
        "transport": "urllib",
    }
    assert item["provenance_valid"] is True

from datetime import datetime, timedelta, timezone
import hashlib
import sqlite3
import uuid

import pytest

from omegaplus_engine.data.provider_transport_attempt_ledger import (
    ProviderTransportAttempt,
    ProviderTransportAttemptLedger,
)


BASE = datetime(2026, 12, 28, 8, 0, tzinfo=timezone.utc)
ENDPOINT = "https://provider.example/v3/fixtures?date=2026-12-28"
SAFE_ENDPOINT = "https://provider.example/v3/fixtures"
REQUEST_ID = str(uuid.uuid4())


def attempt(**overrides):
    values = dict(
        request_id=REQUEST_ID,
        retry_index=0,
        provider_id="api-football",
        request_started_at_utc=BASE,
        response_received_at_utc=BASE + timedelta(seconds=1),
        ledger_recorded_at_utc=BASE + timedelta(seconds=2),
        source_endpoint=SAFE_ENDPOINT,
        http_status=200,
        raw_payload=b'{"response":[]}',
        provenance={"transport": "captured_http_response"},
    )
    values.update(overrides)
    return ProviderTransportAttempt(**values)


def test_records_each_retry_response_as_durable_request_level_evidence(tmp_path):
    ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    first = attempt(
        retry_index=0, http_status=503, raw_payload=b'{"error":"busy"}',
        error_code="http_503",
    )
    second = attempt(
        retry_index=1,
        request_started_at_utc=BASE + timedelta(seconds=3),
        response_received_at_utc=BASE + timedelta(seconds=4),
        ledger_recorded_at_utc=BASE + timedelta(seconds=5),
    )
    first_id = ledger.append(first)
    second_id = ledger.append(second)
    rows = ledger.attempts(REQUEST_ID)
    assert [row["retry_index"] for row in rows] == [0, 1]
    assert [row["outcome"] for row in rows] == ["http_response", "http_response"]
    assert rows[0]["attempt_id"] == first_id
    assert rows[1]["attempt_id"] == second_id
    assert rows[0]["raw_payload_sha256"] == hashlib.sha256(b'{"error":"busy"}').hexdigest()
    assert rows[0]["raw_payload"] == b'{"error":"busy"}'
    assert rows[0]["error_code"] == "http_503"
    assert all(row["collection_kind"] == "prospective" for row in rows)
    assert "fixture" not in rows[0]["provenance_json"]


def test_records_connection_failure_without_claiming_http_response(tmp_path):
    ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    identifier = ledger.append(attempt(
        response_received_at_utc=None, http_status=None, raw_payload=None,
        error_code="TimeoutError",
    ))
    row = ledger.attempts(REQUEST_ID)[0]
    assert row["attempt_id"] == identifier
    assert row["outcome"] == "transport_error"
    assert row["http_status"] is None
    assert row["response_received_at_utc"] is None
    assert row["raw_payload_sha256"] is None


def test_append_only_and_duplicate_retry_index_are_enforced(tmp_path):
    path = tmp_path / "transport.sqlite"
    ledger = ProviderTransportAttemptLedger(path)
    ledger.append(attempt())
    with pytest.raises(ValueError, match="next sequential index"):
        ledger.append(attempt(attempt_id=str(uuid.uuid4())))
    with sqlite3.connect(path) as db:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("UPDATE provider_transport_attempts SET error_code='changed'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            db.execute("DELETE FROM provider_transport_attempts")


@pytest.mark.parametrize(
    "changes",
    [
        {"retry_index": True},
        {"retry_index": -1},
        {"http_status": True},
        {"http_status": 600},
        {"source_endpoint": "https://user:pass@provider.example/api"},
        {"source_endpoint": "https://provider.example/api?token=secret"},
        {"source_endpoint": "https://[::1/api"},
        {"source_endpoint": ENDPOINT},
        {"response_received_at_utc": BASE - timedelta(seconds=1)},
    ],
)
def test_rejects_invalid_attempt_metadata_without_partial_writes(tmp_path, changes):
    ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    with pytest.raises((ValueError, TypeError)):
        ledger.append(attempt(**changes))
    assert ledger.attempts(REQUEST_ID) == ()


def test_connection_error_requires_error_code(tmp_path):
    ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    with pytest.raises(ValueError, match="error_code"):
        ledger.append(attempt(
            response_received_at_utc=None, http_status=None, raw_payload=None,
            error_code=None,
        ))
    assert ledger.attempts(REQUEST_ID) == ()


def test_successful_http_response_requires_exact_bytes_and_receipt_time(tmp_path):
    ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    with pytest.raises(ValueError, match="response_read_error code"):
        ledger.append(attempt(raw_payload=None))
    assert ledger.attempts(REQUEST_ID) == ()
    with pytest.raises(ValueError, match="response_received_at_utc"):
        ledger.append(attempt(response_received_at_utc=None))
    assert ledger.attempts(REQUEST_ID) == ()


def test_retry_indexes_must_be_appended_in_sequence(tmp_path):
    ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    with pytest.raises(ValueError, match="next sequential index"):
        ledger.append(attempt(retry_index=1))
    assert ledger.attempts(REQUEST_ID) == ()
    ledger.append(attempt(retry_index=0))
    with pytest.raises(ValueError, match="next sequential index"):
        ledger.append(attempt(retry_index=2))
    assert [row["retry_index"] for row in ledger.attempts(REQUEST_ID)] == [0]


def test_explicit_empty_attempt_id_is_not_replaced(tmp_path):
    ledger = ProviderTransportAttemptLedger(tmp_path / "transport.sqlite")
    with pytest.raises(ValueError, match="attempt_id"):
        ledger.append(attempt(attempt_id=""))
    assert ledger.attempts(REQUEST_ID) == ()

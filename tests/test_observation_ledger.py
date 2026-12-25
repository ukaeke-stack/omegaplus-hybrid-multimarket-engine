from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import json
import sqlite3

import pytest

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.data.provider_authorization import ProviderAuthorization


T0 = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)
ENDPOINT = "https://api.example.test/v1/matches/42"


def append(ledger, **changes):
    values = {
        "source_name": "approved-demo",
        "source_record_id": "match-42",
        "observed_at_utc": T0,
        "collector_version": "1.0.0",
        "source_endpoint": ENDPOINT,
        "raw_payload": b'{"status":"scheduled"}',
        "response_status": 200,
        "response_headers": {"Content-Type": "application/json", "Authorization": "do-not-store"},
    }
    values.update(changes)
    return ledger.append_observation(**values)


def test_preserves_exact_payload_digest_and_only_safe_headers(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    raw = b'{"score":[2,1]}\n'
    observation_id = append(
        ledger,
        raw_payload=raw,
        response_headers={
            "Content-Type": "application/json",
            "ETag": '"v1"',
            "Authorization": "secret",
            "Set-Cookie": "session=secret",
        },
    )
    row = ledger.observations_as_of(T0)[0]
    assert row["observation_id"] == observation_id
    assert bytes(row["raw_payload"]) == raw
    assert row["payload_sha256"] == hashlib.sha256(raw).hexdigest()
    assert json.loads(row["response_headers_json"]) == {
        "content-type": "application/json", "etag": '"v1"'
    }
    assert "secret" not in row["response_headers_json"]


def test_identical_retry_is_idempotent_but_distinct_payload_is_preserved(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    first = append(ledger)
    retry = append(ledger)
    second = append(ledger, raw_payload=b'{"status":"finished"}')
    assert retry == first
    assert second != first
    assert len(ledger.observations_as_of(T0)) == 2


def test_observations_as_of_and_latest_record_are_point_in_time(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    append(ledger)
    later = T0 + timedelta(hours=2)
    append(ledger, observed_at_utc=later, raw_payload=b'{"status":"finished"}', result_state="finished")
    assert len(ledger.observations_as_of(T0)) == 1
    assert len(ledger.observations_as_of(later)) == 2
    latest = ledger.latest_by_record_as_of(later)
    assert len(latest) == 1
    assert latest[0]["result_state"] == "finished"


def test_endpoint_must_be_https_and_cannot_embed_credentials(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError, match="HTTPS"):
        append(ledger, source_endpoint="http://api.example.test/matches/42")
    with pytest.raises(ValueError, match="credentials"):
        append(ledger, source_endpoint="https://user:password@api.example.test/matches/42")


@pytest.mark.parametrize("field,value", [
    ("source_name", None),
    ("source_record_id", 42),
    ("collector_version", ""),
    ("observed_at_utc", "2026-12-22T08:00:00Z"),
    ("kickoff_at_utc", "2026-12-22T09:00:00Z"),
])
def test_rejects_invalid_required_text_and_timestamp_types(tmp_path, field, value):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError):
        append(ledger, **{field: value})


def test_rejects_empty_payload_and_invalid_status(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError, match="raw_payload"):
        append(ledger, raw_payload=b"")
    with pytest.raises(ValueError, match="HTTP status"):
        append(ledger, response_status=99)


def test_batch_is_atomic_when_one_row_is_invalid(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    first = {
        "source_name": "approved-demo",
        "source_record_id": "match-42",
        "observed_at_utc": T0,
        "collector_version": "1.0.0",
        "source_endpoint": ENDPOINT,
        "raw_payload": b'{"status":"scheduled"}',
    }
    invalid = {**first, "source_record_id": "match-43", "source_endpoint": "http://bad.test"}
    with pytest.raises(ValueError, match="HTTPS"):
        ledger.append_observations_batch([first, invalid])
    assert ledger.observations_as_of(T0) == []


def test_append_only_triggers_reject_mutation(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    append(ledger)
    with sqlite3.connect(ledger.database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("UPDATE provider_observations SET result_state='finished'")
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM provider_observations")


def test_authorization_provenance_must_be_complete_and_consistent(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError, match="approval_reference"):
        append(ledger, rights_review_reference="review-1")
    partial = {
        "approval_reference": "approval-1",
        "rights_review_reference": "review-1",
        "authorization_valid_from_utc": T0 - timedelta(days=1),
        "authorization_valid_until_utc": T0 + timedelta(days=1),
    }
    with pytest.raises(ValueError, match="provenance must be complete"):
        append(ledger, **partial)
    assert ledger.observations_as_of(T0) == []


def test_ledger_rejects_authorization_fingerprint_tampering(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = ProviderAuthorization(
        source_name="approved-demo", approval_reference="approval-1",
        rights_review_reference="review-1", terms_version="terms-v1",
        effective_from_utc=T0 - timedelta(days=1),
        effective_until_utc=T0 + timedelta(days=1),
        approved_competitions=frozenset({"league-1"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1", reviewed_at_utc=T0 - timedelta(days=2),
    )
    with pytest.raises(ValueError, match="fingerprint does not match"):
        append(
            ledger,
            approval_reference=authorization.approval_reference,
            rights_review_reference=authorization.rights_review_reference,
            authorization_valid_from_utc=authorization.effective_from_utc,
            authorization_valid_until_utc=authorization.effective_until_utc,
            terms_version=authorization.terms_version,
            reviewer_id=authorization.reviewer_id,
            reviewed_at_utc=authorization.reviewed_at_utc.isoformat(),
            authorization_fingerprint="sha256:" + "0" * 64,
            approved_competitions_json='["league-1"]',
            permitted_purposes_json='["collection","retention"]',
        )
    assert ledger.observations_as_of(T0) == []



@pytest.mark.parametrize("endpoint", [
    "https://api.example.test/v1/matches/42?api_key=secret",
    "https://api.example.test/v1/matches/42?token=secret",
    "https://api.example.test/v1/matches/42#credential-fragment",
])
def test_endpoint_rejects_query_credentials_and_fragments(tmp_path, endpoint):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError):
        append(ledger, source_endpoint=endpoint)


@pytest.mark.parametrize("payload", [None, 123, bytearray(b"not-bytes")])
def test_raw_payload_rejects_implicit_or_mutable_coercion(tmp_path, payload):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError, match="bytes or a string"):
        append(ledger, raw_payload=payload)


@pytest.mark.parametrize("status", [True, "200", 99, 600])
def test_response_status_requires_valid_integer_http_code(tmp_path, status):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError, match="HTTP status integer"):
        append(ledger, response_status=status)


def test_idempotent_retry_rejects_metadata_drift_even_when_payload_is_identical(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    append(ledger, result_state="scheduled")
    with pytest.raises(ValueError, match="observation metadata"):
        append(ledger, result_state="finished")
    assert len(ledger.observations_as_of(T0)) == 1


def test_batch_rejects_non_mapping_items_before_writing(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    with pytest.raises(ValueError, match="mapping"):
        ledger.append_observations_batch([{"source_name": "x"}, "invalid"])
    assert ledger.observations_as_of(T0) == []


def test_batch_identical_retry_returns_existing_ids(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    item = {
        "source_name": "approved-demo",
        "source_record_id": "match-42",
        "observed_at_utc": T0,
        "collector_version": "1.0.0",
        "source_endpoint": ENDPOINT,
        "raw_payload": b'{"status":"scheduled"}',
    }
    first = ledger.append_observations_batch([item])
    retry = ledger.append_observations_batch([item])
    assert retry == first
    assert len(ledger.observations_as_of(T0)) == 1


def test_authorized_append_checks_collection_and_retention_and_persists_provenance(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = ProviderAuthorization(
        source_name="approved-demo",
        approval_reference="approval-77",
        rights_review_reference="rights-77",
        terms_version="2026-12",
        effective_from_utc=T0 - timedelta(days=1),
        effective_until_utc=T0 + timedelta(days=1),
        approved_competitions=frozenset({"league-1"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1",
        reviewed_at_utc=T0 - timedelta(days=2),
    )
    observation_id = ledger.append_authorized_observation(
        authorization=authorization,
        competition="league-1",
        source_name="approved-demo",
        source_record_id="match-42",
        observed_at_utc=T0,
        collector_version="1.0.0",
        source_endpoint=ENDPOINT,
        raw_payload=b'{"status":"scheduled"}',
    )
    row = ledger.observations_as_of(T0)[0]
    assert row["observation_id"] == observation_id
    assert row["approval_reference"] == "approval-77"
    assert row["rights_review_reference"] == "rights-77"
    assert row["authorization_valid_from_utc"] == (T0 - timedelta(days=1)).isoformat()
    assert row["authorization_valid_until_utc"] == (T0 + timedelta(days=1)).isoformat()
    assert row["terms_version"] == "2026-12"
    assert row["reviewer_id"] == "reviewer-1"
    assert row["reviewed_at_utc"] == (T0 - timedelta(days=2)).isoformat()
    assert row["authorization_fingerprint"] == authorization.authorization_fingerprint
    assert json.loads(row["approved_competitions_json"]) == ["league-1"]
    assert json.loads(row["permitted_purposes_json"]) == ["collection", "retention"]



def test_authorized_idempotent_retry_rejects_changed_rights_provenance(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")

    def authorization(approval):
        return ProviderAuthorization(
            source_name="approved-demo",
            approval_reference=approval,
            rights_review_reference="review-1",
            terms_version="terms-v1",
            effective_from_utc=T0 - timedelta(days=1),
            effective_until_utc=T0 + timedelta(days=1),
            approved_competitions=frozenset({"league-1"}),
            permitted_purposes=frozenset({"collection", "retention"}),
            reviewer_id="reviewer-1",
            reviewed_at_utc=T0 - timedelta(days=2),
        )

    observation = {
        "source_name": "approved-demo",
        "source_record_id": "match-42",
        "observed_at_utc": T0,
        "collector_version": "1.0.0",
        "source_endpoint": ENDPOINT,
        "raw_payload": b'{"status":"scheduled"}',
    }
    first = ledger.append_authorized_observation(
        authorization=authorization("approval-1"),
        competition="league-1",
        **observation,
    )
    with pytest.raises(ValueError, match="conflicts with stored observation metadata"):
        ledger.append_authorized_observation(
            authorization=authorization("approval-2"),
            competition="league-1",
            **observation,
        )
    rows = ledger.observations_as_of(T0)
    assert len(rows) == 1
    assert rows[0]["observation_id"] == first
    assert rows[0]["approval_reference"] == "approval-1"



def test_authorized_append_rejects_missing_retention_permission(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = ProviderAuthorization(
        source_name="approved-demo",
        approval_reference="approval-78",
        rights_review_reference="rights-78",
        terms_version="2026-12",
        effective_from_utc=T0 - timedelta(days=1),
        effective_until_utc=T0 + timedelta(days=1),
        approved_competitions=frozenset({"league-1"}),
        permitted_purposes=frozenset({"collection"}),
        reviewer_id="reviewer-1",
        reviewed_at_utc=T0 - timedelta(days=2),
    )
    with pytest.raises(PermissionError, match="outside the approved rights scope"):
        ledger.append_authorized_observation(
            authorization=authorization,
            competition="league-1",
            source_name="approved-demo",
            source_record_id="match-42",
            observed_at_utc=T0,
            collector_version="1.0.0",
            source_endpoint=ENDPOINT,
            raw_payload=b'{"status":"scheduled"}',
        )
    assert ledger.observations_as_of(T0) == []


def test_authorized_append_rejects_wrong_provider_or_competition(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = ProviderAuthorization(
        source_name="approved-demo",
        approval_reference="approval-79",
        rights_review_reference="rights-79",
        terms_version="2026-12",
        effective_from_utc=T0 - timedelta(days=1),
        effective_until_utc=T0 + timedelta(days=1),
        approved_competitions=frozenset({"league-1"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1",
        reviewed_at_utc=T0 - timedelta(days=2),
    )
    with pytest.raises(PermissionError):
        ledger.append_authorized_observation(
            authorization=authorization,
            competition="league-2",
            source_name="approved-demo",
            source_record_id="match-42",
            observed_at_utc=T0,
            collector_version="1.0.0",
            source_endpoint=ENDPOINT,
            raw_payload=b"payload",
        )
    assert ledger.observations_as_of(T0) == []


def test_authorized_batch_persists_only_scoped_records_with_provenance(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = ProviderAuthorization(
        source_name="approved-demo", approval_reference="approval-42",
        rights_review_reference="review-42", terms_version="terms-2026-12",
        effective_from_utc=T0 - timedelta(days=1),
        effective_until_utc=T0 + timedelta(days=1),
        approved_competitions=frozenset({"NPFL"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1", reviewed_at_utc=T0 - timedelta(days=2),
    )
    rows = [
        {
            "source_name": "approved-demo", "source_record_id": f"match-{i}",
            "competition": "NPFL", "observed_at_utc": T0,
            "collector_version": "1.0.0", "source_endpoint": ENDPOINT,
            "raw_payload": f'{{"id":{i}}}'.encode(),
        }
        for i in (42, 43)
    ]

    ids = ledger.append_authorized_observations_batch(
        authorization=authorization, observations=rows
    )

    assert len(ids) == 2
    stored = ledger.observations_as_of(T0)
    assert len(stored) == 2
    assert {row["approval_reference"] for row in stored} == {"approval-42"}
    assert {row["rights_review_reference"] for row in stored} == {"review-42"}
    assert {row["terms_version"] for row in stored} == {"terms-2026-12"}
    assert {row["reviewer_id"] for row in stored} == {"reviewer-1"}
    assert {row["authorization_fingerprint"] for row in stored} == {authorization.authorization_fingerprint}
    assert {row["approved_competitions_json"] for row in stored} == {'["NPFL"]'}
    assert {row["permitted_purposes_json"] for row in stored} == {'["collection","retention"]'}


def test_authorized_batch_rejects_out_of_scope_record_without_partial_write(tmp_path):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = ProviderAuthorization(
        source_name="approved-demo", approval_reference="approval-42",
        rights_review_reference="review-42", terms_version="terms-2026-12",
        effective_from_utc=T0 - timedelta(days=1),
        effective_until_utc=T0 + timedelta(days=1),
        approved_competitions=frozenset({"NPFL"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1", reviewed_at_utc=T0 - timedelta(days=2),
    )
    rows = [
        {
            "source_name": "approved-demo", "source_record_id": "match-42",
            "competition": "NPFL", "observed_at_utc": T0,
            "collector_version": "1.0.0", "source_endpoint": ENDPOINT,
            "raw_payload": b'{"id":42}',
        },
        {
            "source_name": "approved-demo", "source_record_id": "match-43",
            "competition": "Unapproved League", "observed_at_utc": T0,
            "collector_version": "1.0.0", "source_endpoint": ENDPOINT,
            "raw_payload": b'{"id":43}',
        },
    ]

    with pytest.raises(PermissionError, match="outside the approved rights scope"):
        ledger.append_authorized_observations_batch(
            authorization=authorization, observations=rows
        )
    assert ledger.observations_as_of(T0) == []



@pytest.mark.parametrize("bad_scope", ['[[]]', '[1]', '[true]', '["league-1"," league-2"]'])
def test_ledger_rejects_malformed_authorization_scope_without_type_errors(tmp_path, bad_scope):
    ledger = ObservationLedger(tmp_path / "observations.sqlite")
    authorization = ProviderAuthorization(
        source_name="approved-demo", approval_reference="approval-1",
        rights_review_reference="review-1", terms_version="terms-v1",
        effective_from_utc=T0 - timedelta(days=1),
        effective_until_utc=T0 + timedelta(days=1),
        approved_competitions=frozenset({"league-1"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1", reviewed_at_utc=T0 - timedelta(days=2),
    )
    with pytest.raises(ValueError, match="sorted unique string array"):
        append(
            ledger,
            approval_reference=authorization.approval_reference,
            rights_review_reference=authorization.rights_review_reference,
            authorization_valid_from_utc=authorization.effective_from_utc,
            authorization_valid_until_utc=authorization.effective_until_utc,
            terms_version=authorization.terms_version,
            reviewer_id=authorization.reviewer_id,
            reviewed_at_utc=authorization.reviewed_at_utc.isoformat(),
            authorization_fingerprint=authorization.authorization_fingerprint,
            approved_competitions_json=bad_scope,
            permitted_purposes_json='["collection","retention"]',
        )
    assert ledger.observations_as_of(T0) == []


def test_legacy_ledger_migration_adds_nullable_provenance_without_backfill(tmp_path):
    path = tmp_path / "legacy-observations.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE provider_observations (
            observation_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_name TEXT NOT NULL, source_record_id TEXT NOT NULL,
            observed_at_utc TEXT NOT NULL, collector_version TEXT NOT NULL,
            source_endpoint TEXT NOT NULL, provider_revision TEXT, result_state TEXT,
            kickoff_at_utc TEXT, payload_sha256 TEXT NOT NULL, raw_payload BLOB NOT NULL,
            UNIQUE (source_name, source_record_id, observed_at_utc, payload_sha256)
        )""")
        raw = b'{"legacy":true}'
        db.execute("""INSERT INTO provider_observations
            (source_name, source_record_id, observed_at_utc, collector_version,
             source_endpoint, payload_sha256, raw_payload)
            VALUES (?, ?, ?, ?, ?, ?, ?)""",
            ("old-provider", "old-match", T0.isoformat(), "0.1", ENDPOINT,
             hashlib.sha256(raw).hexdigest(), raw))
    ledger = ObservationLedger(path)
    row = ledger.observations_as_of(T0)[0]
    for field in ("terms_version", "reviewer_id", "reviewed_at_utc",
                  "authorization_fingerprint", "approved_competitions_json",
                  "permitted_purposes_json"):
        assert row[field] is None
    assert bytes(row["raw_payload"]) == raw

from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import hmac
import sqlite3

import pytest

from omegaplus_engine.data.result_evidence import HMACResultEvidenceVerifier
from omegaplus_engine.data.result_evidence_store import ImmutableResultEvidenceStore

NOW = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
SECRET = b"provider-signing-secret-material-32-bytes-minimum"
SOURCE = "provider-a"
KEY_ID = "results-v1"


def verified(body=b'{ "fixture_id": "fx-1", "status": "finished" }'):
    stamp = str(int(NOW.timestamp()))
    signature = hmac.new(SECRET, stamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return HMACResultEvidenceVerifier({(SOURCE, KEY_ID): SECRET}).verify(
        source_id=SOURCE, key_id=KEY_ID, timestamp=stamp,
        signature_hex=signature, raw_body=body, now=NOW,
    )


def test_persists_exact_signed_bytes_and_provenance(tmp_path):
    evidence = verified()
    with ImmutableResultEvidenceStore(tmp_path / "evidence.sqlite") as store:
        row = store.persist(evidence, inserted_at_utc=NOW)
        loaded = store.get(row.evidence_id)
        assert loaded == row
        assert loaded.raw_body == evidence.raw_body
        assert loaded.payload_sha256 == "sha256:" + hashlib.sha256(evidence.raw_body).hexdigest()
        assert loaded.source_id == SOURCE
        assert loaded.key_id == KEY_ID
        assert loaded.timestamp_header == evidence.timestamp_header
        assert loaded.signature_hex == evidence.signature_hex
        assert loaded.provider_timestamp == NOW
        assert loaded.verified_at_utc == NOW


def test_repeated_identical_response_is_idempotent(tmp_path):
    evidence = verified()
    with ImmutableResultEvidenceStore(tmp_path / "evidence.sqlite") as store:
        first = store.persist(evidence, inserted_at_utc=NOW)
        second = store.persist(evidence, inserted_at_utc=NOW)
        assert second.evidence_id == first.evidence_id
        assert len(store.list_for_source(SOURCE)) == 1


def test_same_bytes_from_different_sources_are_separate_evidence(tmp_path):
    evidence = verified()
    other_source = replace(evidence, source_id="provider-b")
    with ImmutableResultEvidenceStore(tmp_path / "evidence.sqlite") as store:
        first = store.persist(evidence, inserted_at_utc=NOW)
        second = store.persist(other_source, inserted_at_utc=NOW)
        assert first.evidence_id != second.evidence_id
        assert store.list_for_source(SOURCE)[0].source_id == SOURCE
        assert store.list_for_source("provider-b")[0].source_id == "provider-b"


def test_rejects_update_and_delete_attempts(tmp_path):
    with ImmutableResultEvidenceStore(tmp_path / "evidence.sqlite") as store:
        row = store.persist(verified(), inserted_at_utc=NOW)
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._db.execute("UPDATE result_evidence SET key_id = 'changed' WHERE evidence_id = ?",
                              (row.evidence_id,))
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            store._db.execute("DELETE FROM result_evidence WHERE evidence_id = ?",
                              (row.evidence_id,))


def test_rejects_non_verified_or_hash_mismatched_input(tmp_path):
    with ImmutableResultEvidenceStore(tmp_path / "evidence.sqlite") as store:
        with pytest.raises(ValueError, match="produced by"):
            store.persist({"source_id": SOURCE})
        tampered = replace(verified(), raw_body=b'{"tampered":true}')
        with pytest.raises(ValueError, match="SHA-256"):
            store.persist(tampered)


def test_database_survives_reopen_and_limits_are_validated(tmp_path):
    path = tmp_path / "evidence.sqlite"
    with ImmutableResultEvidenceStore(path) as store:
        saved = store.persist(verified(), inserted_at_utc=NOW)
    with ImmutableResultEvidenceStore(path) as reopened:
        reloaded = reopened.get(saved.evidence_id)
        assert reloaded.raw_body == verified().raw_body
        assert reloaded.timestamp_header == saved.timestamp_header
        assert reloaded.signature_hex == saved.signature_hex
        with pytest.raises(ValueError, match="between 1 and 1000"):
            reopened.list_for_source(SOURCE, limit=0)



def test_legacy_database_rows_migrate_but_lack_reverification_material(tmp_path):
    path = tmp_path / "legacy.sqlite"
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE result_evidence (
            evidence_id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id TEXT NOT NULL, key_id TEXT NOT NULL,
            provider_timestamp TEXT NOT NULL, verified_at_utc TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL, raw_body BLOB NOT NULL,
            inserted_at_utc TEXT NOT NULL, UNIQUE(source_id, payload_sha256)
        );
    """)
    db.execute(
        "INSERT INTO result_evidence (source_id,key_id,provider_timestamp,verified_at_utc,payload_sha256,raw_body,inserted_at_utc) VALUES (?,?,?,?,?,?,?)",
        (SOURCE, KEY_ID, NOW.isoformat(), NOW.isoformat(), "sha256:legacy", b'{"status":"finished"}', NOW.isoformat()),
    )
    db.commit()
    db.close()
    with ImmutableResultEvidenceStore(path) as migrated:
        row = migrated.get(1)
        assert row.timestamp_header is None
        assert row.signature_hex is None

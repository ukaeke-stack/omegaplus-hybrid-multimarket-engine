from datetime import datetime, timezone
import hashlib
import sqlite3
import pytest
from omegaplus_engine.data.ingest_evidence import ChronologyDecision, QuarantineReason, capture_raw_response, parse_provider_timestamp
from omegaplus_engine.data.ingestion_boundary import IngestionBoundaryResult
from omegaplus_engine.data.provider_contract import TimestampSemantics
from omegaplus_engine.data.raw_evidence_store import SQLiteRawEvidenceStore

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=timezone.utc)

def make_result(body=b'{"ok":true}', correlation="req-1", reason=None):
    evidence = capture_raw_response(source_id="synthetic-provider", request_correlation_id=correlation, retrieved_at_utc=NOW, raw_body=body, response_headers={"Content-Type": "application/json", "Authorization": "Bearer secret"})
    published = parse_provider_timestamp("2026-12-18T11:59:00Z", TimestampSemantics.UTC_TIMESTAMP)
    return IngestionBoundaryResult(evidence=evidence, chronology=ChronologyDecision(reason is None, reason), published_at=published, kickoff_at=None)

def test_persists_exact_bytes_and_safe_metadata_across_restart(tmp_path):
    path = tmp_path / "raw.sqlite"
    store = SQLiteRawEvidenceStore(path)
    result = make_result(body=b'{"ordered": [2,1], "raw": true}')
    saved = store.persist(result, persisted_at_utc=NOW)
    loaded = SQLiteRawEvidenceStore(path).get(saved["evidence_id"])
    assert loaded["raw_body"] == b'{"ordered": [2,1], "raw": true}'
    assert loaded["body_sha256"] == hashlib.sha256(loaded["raw_body"]).hexdigest()
    assert loaded["published_precision"] == "second"
    assert ("authorization", "Bearer secret") not in loaded["response_headers"]
    assert store.verify_integrity()

def test_exact_replay_is_idempotent(tmp_path):
    store = SQLiteRawEvidenceStore(tmp_path / "raw.sqlite")
    first = store.persist(make_result(correlation="req-replay"), persisted_at_utc=NOW)
    replay = store.persist(make_result(correlation="req-replay"), persisted_at_utc=NOW)
    assert first["status"] == "evidence_persisted"
    assert replay == {"status": "exact_replay", "evidence_id": first["evidence_id"]}

def test_correlation_reuse_with_different_body_is_rejected(tmp_path):
    store = SQLiteRawEvidenceStore(tmp_path / "raw.sqlite")
    store.persist(make_result(body=b"first", correlation="req-conflict"), persisted_at_utc=NOW)
    with pytest.raises(ValueError, match="conflicting reuse"):
        store.persist(make_result(body=b"second", correlation="req-conflict"), persisted_at_utc=NOW)

def test_quarantine_is_persisted_and_queryable(tmp_path):
    store = SQLiteRawEvidenceStore(tmp_path / "raw.sqlite")
    result = make_result(reason=QuarantineReason.INVALID_PROVIDER_TIMESTAMP)
    saved = store.persist(result, persisted_at_utc=NOW)
    rows = store.list_quarantined(source_id="synthetic-provider")
    assert len(rows) == 1 and rows[0]["evidence_id"] == saved["evidence_id"]
    assert rows[0]["quarantine_reason"] == "invalid_provider_timestamp"
    assert store.get(saved["evidence_id"])["chronology_accepted"] == 0

def test_raw_evidence_rows_are_immutable(tmp_path):
    store = SQLiteRawEvidenceStore(tmp_path / "raw.sqlite")
    store.persist(make_result(), persisted_at_utc=NOW)
    with sqlite3.connect(store.database) as db:
        with pytest.raises(sqlite3.IntegrityError, match="immutable"):
            db.execute("DELETE FROM raw_response_evidence")

def test_corrupt_raw_body_fails_integrity_check(tmp_path):
    store = SQLiteRawEvidenceStore(tmp_path / "raw.sqlite")
    saved = store.persist(make_result(), persisted_at_utc=NOW)
    with sqlite3.connect(store.database) as db:
        db.execute("DROP TRIGGER raw_evidence_no_update")
        db.execute("UPDATE raw_response_evidence SET raw_body=? WHERE evidence_id=?", (sqlite3.Binary(b"corrupt"), saved["evidence_id"]))
    with pytest.raises(ValueError, match="digest integrity"):
        store.get(saved["evidence_id"])
    assert not store.verify_integrity()


def test_find_by_source_digest_returns_integrity_checked_exact_evidence(tmp_path):
    store = SQLiteRawEvidenceStore(tmp_path / "raw.sqlite")
    result = make_result(body=b"exact provider payload", correlation="lookup-1")
    saved = store.persist(result, persisted_at_utc=NOW)
    matches = store.find_by_source_digest(
        "synthetic-provider", hashlib.sha256(b"exact provider payload").hexdigest()
    )
    assert len(matches) == 1
    assert matches[0]["evidence_id"] == saved["evidence_id"]
    assert matches[0]["raw_body"] == b"exact provider payload"
    assert store.find_by_source_digest("another-provider", matches[0]["body_sha256"]) == ()

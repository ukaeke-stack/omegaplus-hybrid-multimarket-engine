import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.authorization_provenance_audit import (
    audit_authorization_provenance,
    reconstruct_authorization_fingerprint,
)
from omegaplus_engine.data.provider_authorization import ProviderAuthorization


def authorization():
    return ProviderAuthorization(
        source_name="api-football",
        approval_reference="approval-1",
        rights_review_reference="review-1",
        terms_version="terms-v2",
        effective_from_utc=datetime(2026, 12, 1, tzinfo=timezone.utc),
        effective_until_utc=datetime(2027, 1, 1, tzinfo=timezone.utc),
        approved_competitions=frozenset({"League A", "League B"}),
        permitted_purposes=frozenset({"collection", "retention"}),
        reviewer_id="reviewer-1",
        reviewed_at_utc=datetime(2026, 11, 30, tzinfo=timezone.utc),
    )


def persisted_row(auth=None):
    auth = auth or authorization()
    return {
        "source": auth.source_name,
        "approval_reference": auth.approval_reference,
        "rights_review_reference": auth.rights_review_reference,
        "authorization_valid_from_utc": "2026-12-01T00:00:00Z",
        "authorization_valid_until_utc": "2027-01-01T00:00:00Z",
        "terms_version": auth.terms_version,
        "reviewer_id": auth.reviewer_id,
        "reviewed_at_utc": "2026-11-30T00:00:00Z",
        "authorization_fingerprint": auth.authorization_fingerprint,
        "approved_competitions_json": json.dumps(sorted(auth.approved_competitions), separators=(",", ":")),
        "permitted_purposes_json": json.dumps(sorted(auth.permitted_purposes), separators=(",", ":")),
    }


def test_reconstructs_provider_authorization_fingerprint():
    row = persisted_row()
    assert reconstruct_authorization_fingerprint(row) == row["authorization_fingerprint"]


def test_audit_accepts_authorized_and_legacy_rows_without_backfilling():
    result = audit_authorization_provenance([persisted_row(), {"source": "old-provider"}])
    assert result["status"] == "review_required"
    assert result["authorized_valid"] == 1
    assert result["legacy_unscoped"] == 1
    assert result["legacy_provenance_unverifiable"] is True
    assert result["invalid"] == 0
    assert result["legal_rights_verified"] is False


def test_audit_detects_fingerprint_mismatch():
    row = persisted_row()
    row["reviewer_id"] = "tampered-reviewer"
    result = audit_authorization_provenance([row])
    assert result["status"] == "review_required"
    assert result["invalid"] == 1
    assert "does not match" in result["findings"][0]["reason"]


def test_audit_rejects_partial_authorization_metadata():
    row = persisted_row()
    row["permitted_purposes_json"] = None
    result = audit_authorization_provenance([row])
    assert result["invalid"] == 1
    assert "permitted_purposes_json" in result["findings"][0]["reason"]


@pytest.mark.parametrize("bad", ['["League B","League A"]', '["League A","League A"]', "{}", "not-json"])
def test_reconstruction_rejects_noncanonical_competition_scopes(bad):
    row = persisted_row()
    row["approved_competitions_json"] = bad
    with pytest.raises(ValueError, match="sorted unique|invalid JSON"):
        reconstruct_authorization_fingerprint(row)


def test_read_only_database_audit_reports_supported_store_integrity(tmp_path):
    import sqlite3
    from omegaplus_engine.data.authorization_provenance_database import audit_database

    path = tmp_path / "provenance.sqlite"
    row = persisted_row()
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE match_observations (
        source TEXT, approval_reference TEXT, rights_review_reference TEXT,
        authorization_valid_from_utc TEXT, authorization_valid_until_utc TEXT,
        terms_version TEXT, reviewer_id TEXT, reviewed_at_utc TEXT,
        authorization_fingerprint TEXT, approved_competitions_json TEXT,
        permitted_purposes_json TEXT
    )""")
    db.execute(
        "INSERT INTO match_observations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        tuple(row[field] for field in (
            "source", "approval_reference", "rights_review_reference",
            "authorization_valid_from_utc", "authorization_valid_until_utc",
            "terms_version", "reviewer_id", "reviewed_at_utc",
            "authorization_fingerprint", "approved_competitions_json",
            "permitted_purposes_json",
        )),
    )
    db.commit()
    db.close()

    result = audit_database(path)
    assert result["status"] == "clean"
    assert result["stores_audited"] == 1
    assert result["stores"]["match_observations"]["authorized_valid"] == 1
    assert result["stores"]["fixture_observations"]["status"] == "not_present"


def test_read_only_database_audit_does_not_mutate_database(tmp_path):
    import sqlite3
    from omegaplus_engine.data.authorization_provenance_database import audit_database

    path = tmp_path / "legacy.sqlite"
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE fixture_observations (source TEXT)")
    db.execute("INSERT INTO fixture_observations VALUES ('api-football')")
    db.commit()
    db.close()

    result = audit_database(path)
    assert result["status"] == "review_required"
    assert result["stores"]["fixture_observations"]["legacy_provenance_unverifiable"] is True
    db = sqlite3.connect(path)
    assert db.execute("SELECT COUNT(*) FROM fixture_observations").fetchone()[0] == 1
    assert db.execute("PRAGMA table_info(fixture_observations)").fetchall() == [(0, "source", "TEXT", 0, None, 0)]
    db.close()


def test_reconstruction_rejects_review_after_effective_start():
    row = persisted_row()
    row["reviewed_at_utc"] = "2026-12-02T00:00:00Z"
    with pytest.raises(ValueError, match="review occurs after"):
        reconstruct_authorization_fingerprint(row)


def test_reconstruction_rejects_unsupported_purpose_scope():
    row = persisted_row()
    row["permitted_purposes_json"] = '["collection","wagering"]'
    with pytest.raises(ValueError, match="unsupported purpose"):
        reconstruct_authorization_fingerprint(row)


def test_database_audit_includes_append_only_provider_observation_ledger(tmp_path):
    import sqlite3
    from omegaplus_engine.data.authorization_provenance_database import audit_database

    path = tmp_path / "capture-ledger.sqlite"
    row = persisted_row()
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE provider_observations (
        source_name TEXT, approval_reference TEXT, rights_review_reference TEXT,
        authorization_valid_from_utc TEXT, authorization_valid_until_utc TEXT,
        terms_version TEXT, reviewer_id TEXT, reviewed_at_utc TEXT,
        authorization_fingerprint TEXT, approved_competitions_json TEXT,
        permitted_purposes_json TEXT
    )""")
    fields = (
        "approval_reference", "rights_review_reference",
        "authorization_valid_from_utc", "authorization_valid_until_utc",
        "terms_version", "reviewer_id", "reviewed_at_utc",
        "authorization_fingerprint", "approved_competitions_json",
        "permitted_purposes_json",
    )
    db.execute(
        "INSERT INTO provider_observations VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (row["source"], *(row[field] for field in fields)),
    )
    db.commit()
    db.close()

    result = audit_database(path)
    assert result["status"] == "review_required"
    assert result["stores"]["provider_observations"]["authorized_valid"] == 1
    assert result["stores_audited"] == 1
    assert result["observation_ledger_checkpoints"]["status"] == "no_checkpoints"

def test_database_audit_surfaces_observation_ledger_checkpoint_tampering(tmp_path):
    import sqlite3
    from omegaplus_engine.data.authorization_provenance_database import audit_database
    from omegaplus_engine.data.observation_ledger import ObservationLedger
    from omegaplus_engine.data.observation_ledger_checkpoints import (
        create_observation_ledger_checkpoint,
    )

    path = tmp_path / "checkpoint-audit.sqlite"
    ledger = ObservationLedger(path)
    observed_at = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)
    ledger.append_observation(
        source_name="legacy-demo",
        source_record_id="fixture-1",
        observed_at_utc=observed_at,
        collector_version="1.0.0",
        source_endpoint="https://api.example.test/fixtures/1",
        raw_payload=b'{"status":"scheduled"}',
    )
    create_observation_ledger_checkpoint(path, created_at_utc=observed_at)

    clean = audit_database(path)
    assert clean["observation_ledger_checkpoints"]["status"] == "clean"

    with sqlite3.connect(path) as db:
        db.execute("DROP TRIGGER provider_observations_no_update")
        db.execute(
            "UPDATE provider_observations SET result_state='finished' WHERE observation_id=1"
        )

    tampered = audit_database(path)
    assert tampered["status"] == "review_required"
    assert tampered["observation_ledger_checkpoints"]["status"] == "tampered"

def test_database_audit_requires_checkpoint_refresh_after_new_ledger_rows(tmp_path):
    from omegaplus_engine.data.authorization_provenance_database import audit_database
    from omegaplus_engine.data.observation_ledger import ObservationLedger
    from omegaplus_engine.data.observation_ledger_checkpoints import (
        create_observation_ledger_checkpoint,
    )

    path = tmp_path / "stale-checkpoint.sqlite"
    ledger = ObservationLedger(path)
    auth = authorization()
    observed_at = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)
    ledger.append_authorized_observation(
        authorization=auth,
        competition="League A",
        source_name=auth.source_name,
        source_record_id="fixture-1",
        observed_at_utc=observed_at,
        collector_version="1.0.0",
        source_endpoint="https://api.example.test/fixtures/1",
        raw_payload=b'{"status":"scheduled"}',
    )
    create_observation_ledger_checkpoint(path, created_at_utc=observed_at)

    clean = audit_database(path)
    assert clean["status"] == "clean"
    assert clean["observation_ledger_checkpoints"]["status"] == "clean"

    ledger.append_authorized_observation(
        authorization=auth,
        competition="League A",
        source_name=auth.source_name,
        source_record_id="fixture-2",
        observed_at_utc=observed_at.replace(minute=1),
        collector_version="1.0.0",
        source_endpoint="https://api.example.test/fixtures/2",
        raw_payload=b'{"status":"scheduled","id":2}',
    )
    result = audit_database(path)
    assert result["status"] == "review_required"
    assert result["stores"]["provider_observations"]["authorized_valid"] == 2
    assert result["observation_ledger_checkpoints"]["status"] == "checkpoint_stale"
    assert result["observation_ledger_checkpoints"]["uncheckpointed_rows"] == 1

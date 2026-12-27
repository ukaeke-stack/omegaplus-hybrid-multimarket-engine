from __future__ import annotations

from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.data.observation_ledger import ObservationLedger
from omegaplus_engine.data.observation_ledger_checkpoints import (
    create_observation_ledger_checkpoint,
    verify_observation_ledger_checkpoints,
)


T0 = datetime(2026, 12, 22, 8, 0, tzinfo=timezone.utc)
ENDPOINT = "https://api.example.test/v1/matches/42"


def _append(ledger, *, record_id="match-42", payload=b'{"status":"scheduled"}', observed=T0):
    return ledger.append_observation(
        source_name="demo-provider",
        source_record_id=record_id,
        observed_at_utc=observed,
        collector_version="1.0.0",
        source_endpoint=ENDPOINT,
        raw_payload=payload,
        response_status=200,
    )


def test_checkpoint_verifies_and_tracks_later_uncheckpointed_rows(tmp_path):
    database = tmp_path / "ledger.sqlite"
    ledger = ObservationLedger(database)
    _append(ledger)
    first = create_observation_ledger_checkpoint(database, created_at_utc=T0)
    assert first["status"] == "checkpoint_created"
    assert first["row_count"] == 1
    assert verify_observation_ledger_checkpoints(database)["status"] == "clean"

    _append(
        ledger,
        record_id="match-43",
        payload=b'{"status":"scheduled","id":43}',
        observed=T0 + timedelta(minutes=1),
    )
    interim = verify_observation_ledger_checkpoints(database)
    assert interim["status"] == "checkpoint_stale"
    assert interim["uncheckpointed_rows"] == 1

    second = create_observation_ledger_checkpoint(
        database, created_at_utc=T0 + timedelta(minutes=2)
    )
    assert second["checkpoint_id"] == 2
    final = verify_observation_ledger_checkpoints(database)
    assert final["status"] == "clean"
    assert final["checkpoints_verified"] == 2
    assert final["rows_verified"] == 2
    assert final["uncheckpointed_rows"] == 0


def test_checkpoint_detects_row_tampering_after_sql_triggers_are_bypassed(tmp_path):
    database = tmp_path / "ledger.sqlite"
    ledger = ObservationLedger(database)
    _append(ledger)
    create_observation_ledger_checkpoint(database, created_at_utc=T0)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER provider_observations_no_update")
        connection.execute(
            "UPDATE provider_observations SET result_state='finished' WHERE observation_id=1"
        )

    report = verify_observation_ledger_checkpoints(database)
    assert report["status"] == "tampered"
    assert report["findings"][0]["reason"] == "ledger_chain_digest_mismatch"


def test_checkpoint_records_are_append_only_under_normal_sql_access(tmp_path):
    database = tmp_path / "ledger.sqlite"
    ledger = ObservationLedger(database)
    _append(ledger)
    create_observation_ledger_checkpoint(database, created_at_utc=T0)

    with sqlite3.connect(database) as connection:
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute(
                "UPDATE provider_observation_checkpoints SET row_count=2"
            )
        with pytest.raises(sqlite3.IntegrityError, match="append-only"):
            connection.execute("DELETE FROM provider_observation_checkpoints")



@pytest.mark.parametrize(
    "operation",
    [create_observation_ledger_checkpoint, verify_observation_ledger_checkpoints],
)
def test_checkpoint_commands_do_not_create_missing_database(tmp_path, operation):
    database = tmp_path / "missing.sqlite"
    with pytest.raises(FileNotFoundError, match="database does not exist"):
        operation(database)
    assert not database.exists()


def test_checkpoint_refuses_empty_or_unchanged_ledger(tmp_path):
    database = tmp_path / "ledger.sqlite"
    ObservationLedger(database)
    with pytest.raises(ValueError, match="empty observation ledger"):
        create_observation_ledger_checkpoint(database, created_at_utc=T0)

    ledger = ObservationLedger(database)
    _append(ledger)
    create_observation_ledger_checkpoint(database, created_at_utc=T0)
    with pytest.raises(ValueError, match="no new observations"):
        create_observation_ledger_checkpoint(
            database, created_at_utc=T0 + timedelta(minutes=1)
        )


def test_checkpoint_creation_refuses_to_anchor_already_tampered_ledger(tmp_path):
    database = tmp_path / "ledger.sqlite"
    ledger = ObservationLedger(database)
    _append(ledger)
    create_observation_ledger_checkpoint(database, created_at_utc=T0)

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER provider_observations_no_update")
        connection.execute(
            "UPDATE provider_observations SET result_state='finished' WHERE observation_id=1"
        )

    with pytest.raises(ValueError, match="existing ledger checkpoints are invalid"):
        create_observation_ledger_checkpoint(
            database, created_at_utc=T0 + timedelta(minutes=1)
        )



def test_external_anchor_round_trip_detects_database_checkpoint_rewrite(tmp_path):
    from omegaplus_engine.data.observation_ledger_checkpoints import (
        export_observation_ledger_anchor,
        verify_external_observation_ledger_anchor,
    )

    database = tmp_path / "ledger.sqlite"
    manifest = tmp_path / "anchors" / "checkpoint.json"
    ledger = ObservationLedger(database)
    _append(ledger)
    create_observation_ledger_checkpoint(database, created_at_utc=T0)

    exported = export_observation_ledger_anchor(database, manifest)
    assert exported["status"] == "anchor_exported"
    assert verify_external_observation_ledger_anchor(database, manifest)["status"] == "clean"

    with sqlite3.connect(database) as connection:
        connection.execute("DROP TRIGGER provider_observation_checkpoints_no_update")
        connection.execute(
            "UPDATE provider_observation_checkpoints SET checkpoint_sha256=? "
            "WHERE checkpoint_id=1",
            ("0" * 64,),
        )
    report = verify_external_observation_ledger_anchor(database, manifest)
    assert report["status"] == "tampered"


def test_external_anchor_export_refuses_stale_ledger(tmp_path):
    from omegaplus_engine.data.observation_ledger_checkpoints import (
        export_observation_ledger_anchor,
    )

    database = tmp_path / "ledger.sqlite"
    ledger = ObservationLedger(database)
    _append(ledger)
    create_observation_ledger_checkpoint(database, created_at_utc=T0)
    _append(ledger, record_id="match-43", observed=T0 + timedelta(minutes=1))

    with pytest.raises(ValueError, match="requires a clean ledger"):
        export_observation_ledger_anchor(database, tmp_path / "anchor.json")


def test_external_anchor_destination_cannot_overwrite_ledger_database(tmp_path):
    from omegaplus_engine.data.observation_ledger_checkpoints import (
        export_observation_ledger_anchor,
    )

    database = tmp_path / "ledger.sqlite"
    ledger = ObservationLedger(database)
    _append(ledger)
    create_observation_ledger_checkpoint(database, created_at_utc=T0)

    with pytest.raises(ValueError, match="must not overwrite the ledger database"):
        export_observation_ledger_anchor(database, database)
    assert verify_observation_ledger_checkpoints(database)["status"] == "clean"


def test_external_anchor_verification_rejects_malformed_digest_and_boolean_count(tmp_path):
    import json
    from omegaplus_engine.data.observation_ledger_checkpoints import (
        export_observation_ledger_anchor,
        verify_external_observation_ledger_anchor,
    )

    database = tmp_path / "ledger.sqlite"
    ledger = ObservationLedger(database)
    _append(ledger)
    create_observation_ledger_checkpoint(database, created_at_utc=T0)
    manifest_path = tmp_path / "anchor.json"
    export_observation_ledger_anchor(database, manifest_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    manifest["row_count"] = True
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="row_count must be a non-negative integer"):
        verify_external_observation_ledger_anchor(database, manifest_path)

    manifest["row_count"] = 1
    manifest["checkpoint_sha256"] = "z" * 64
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="checkpoint_sha256 must be lowercase SHA-256"):
        verify_external_observation_ledger_anchor(database, manifest_path)

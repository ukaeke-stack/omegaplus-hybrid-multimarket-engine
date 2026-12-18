"""Isolated SQLite backup/restore drill for the durable integrity audit store."""
from datetime import datetime, timezone
import sqlite3

from omegaplus_engine.data.integrity_audit import AuditEvent, AuditEventType
from omegaplus_engine.data.sqlite_integrity_audit import SQLiteIntegrityAuditStore
from omegaplus_engine.data.backup_artifact_evidence import (
    create_backup_artifact_evidence,
    verify_backup_artifact,
)


def test_sqlite_audit_backup_restores_verified_chain_in_isolated_database(tmp_path):
    source_path = tmp_path / "source-audit.sqlite"
    backup_path = tmp_path / "audit-backup.sqlite"
    restored_path = tmp_path / "restored-audit.sqlite"

    source = SQLiteIntegrityAuditStore(source_path)
    source.append(AuditEvent(
        event_id="backup-drill-event-1",
        event_type=AuditEventType.SOURCE_RETRIEVED,
        occurred_at_utc=datetime(2026, 12, 18, 8, tzinfo=timezone.utc),
        source_id="test-source-a",
    ))
    source.append(AuditEvent(
        event_id="backup-drill-event-2",
        event_type=AuditEventType.SOURCE_RETRIEVED,
        occurred_at_utc=datetime(2026, 12, 18, 9, tzinfo=timezone.utc),
        source_id="test-source-b",
    ))
    expected = source.load()
    assert expected.verify() is True

    # Use SQLite's online backup API rather than copying a potentially live DB file.
    with sqlite3.connect(source_path) as source_connection:
        with sqlite3.connect(backup_path) as backup_connection:
            source_connection.backup(backup_connection)

    artifact_bytes = backup_path.read_bytes()
    evidence = create_backup_artifact_evidence(
        "isolated-audit-backup-drill",
        artifact_bytes,
        media_type="application/vnd.sqlite3",
    )
    assert verify_backup_artifact(artifact_bytes, evidence) is True

    # Restore only into a separate temporary database; never touch production data.
    restored_path.write_bytes(artifact_bytes)
    restored = SQLiteIntegrityAuditStore(restored_path)
    actual = restored.load()
    assert actual.verify() is True
    assert actual.entries == expected.entries
    assert actual.head_hash == expected.head_hash
    assert len(actual.entries) == 2

    source.close()

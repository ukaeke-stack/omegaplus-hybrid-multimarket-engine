import pytest

from omegaplus_engine.data.backup_artifact_evidence import (
    BackupArtifactEvidence,
    create_backup_artifact_evidence,
    verify_backup_artifact,
)


def test_backup_artifact_evidence_verifies_exact_bytes():
    payload = b"sqlite backup snapshot bytes"
    evidence = create_backup_artifact_evidence(
        "audit-backup-2026-12-18", payload, media_type="application/vnd.sqlite3",
    )
    assert evidence.byte_length == len(payload)
    assert verify_backup_artifact(payload, evidence) is True


def test_backup_artifact_evidence_detects_content_or_length_change():
    payload = b"backup-content"
    evidence = create_backup_artifact_evidence("backup-1", payload, media_type="application/octet-stream")
    assert verify_backup_artifact(b"backup-content!", evidence) is False
    assert verify_backup_artifact(b"backup-conten", evidence) is False


def test_backup_artifact_evidence_is_immutable_and_schema_checked():
    evidence = create_backup_artifact_evidence("backup-1", b"x", media_type="application/octet-stream")
    with pytest.raises((AttributeError, TypeError)):
        evidence.sha256 = "0" * 64
    with pytest.raises(ValueError, match="SHA-256"):
        BackupArtifactEvidence("backup-1", "not-a-digest", 1, "application/octet-stream")
    with pytest.raises(ValueError, match="byte_length"):
        BackupArtifactEvidence("backup-1", "0" * 64, True, "application/octet-stream")


def test_backup_artifact_helpers_reject_wrong_types():
    with pytest.raises(TypeError, match="bytes"):
        create_backup_artifact_evidence("backup-1", "not bytes", media_type="text/plain")
    with pytest.raises(TypeError, match="bytes"):
        verify_backup_artifact("not bytes", object())
    with pytest.raises(TypeError, match="BackupArtifactEvidence"):
        verify_backup_artifact(b"x", object())

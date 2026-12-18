"""Content-integrity evidence for externally retained recovery artifacts.

The module hashes caller-supplied bytes; it performs no filesystem, cloud, or
backup-service operations and never claims that an artifact is restorable.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import re


@dataclass(frozen=True, slots=True)
class BackupArtifactEvidence:
    artifact_id: str
    sha256: str
    byte_length: int
    media_type: str

    def __post_init__(self) -> None:
        if not isinstance(self.artifact_id, str) or not self.artifact_id.strip():
            raise ValueError("artifact_id must be non-empty")
        if not isinstance(self.sha256, str) or re.fullmatch(r"[0-9a-f]{64}", self.sha256) is None:
            raise ValueError("sha256 must be a lowercase SHA-256 hex digest")
        if isinstance(self.byte_length, bool) or not isinstance(self.byte_length, int) or self.byte_length < 0:
            raise ValueError("byte_length must be a non-negative integer")
        if not isinstance(self.media_type, str) or not self.media_type.strip():
            raise ValueError("media_type must be non-empty")


def create_backup_artifact_evidence(
    artifact_id: str, payload: bytes, *, media_type: str,
) -> BackupArtifactEvidence:
    """Create a digest receipt for exact artifact bytes supplied by the caller."""
    if not isinstance(payload, bytes):
        raise TypeError("payload must be bytes")
    return BackupArtifactEvidence(
        artifact_id=artifact_id,
        sha256=hashlib.sha256(payload).hexdigest(),
        byte_length=len(payload),
        media_type=media_type,
    )


def verify_backup_artifact(
    payload: bytes, evidence: BackupArtifactEvidence,
) -> bool:
    """Return true only when the exact bytes match the recorded digest and length."""
    if not isinstance(payload, bytes):
        raise TypeError("payload must be bytes")
    if not isinstance(evidence, BackupArtifactEvidence):
        raise TypeError("evidence must be BackupArtifactEvidence")
    return (
        len(payload) == evidence.byte_length
        and hashlib.sha256(payload).hexdigest() == evidence.sha256
    )

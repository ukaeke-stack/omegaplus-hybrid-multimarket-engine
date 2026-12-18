"""External-retention contract and audit-store comparison for signed checkpoints.

The protocol deliberately has no local-file implementation: an archive must be
provided by a separately administered retention system to create an independent
security boundary. InMemoryCheckpointArchive is test-only.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Protocol, Sequence

from .evidence_checkpoint import SignedAuditCheckpoint, verify_audit_checkpoint


class CheckpointArchive(Protocol):
    """Append-only archive contract; implementations must retain data independently."""

    def append(self, checkpoint: SignedAuditCheckpoint, *, public_key_raw: bytes) -> None: ...

    def list_checkpoints(self) -> Sequence[SignedAuditCheckpoint]: ...


class InMemoryCheckpointArchive:
    """Test fixture only. Not durable, remote, or an independent security boundary."""

    def __init__(self) -> None:
        self._checkpoints: list[SignedAuditCheckpoint] = []

    def append(self, checkpoint: SignedAuditCheckpoint, *, public_key_raw: bytes) -> None:
        if not verify_audit_checkpoint(checkpoint, public_key_raw=public_key_raw):
            raise ValueError("checkpoint signature is invalid")
        if self._checkpoints:
            previous = self._checkpoints[-1]
            if checkpoint.signer_id != previous.signer_id:
                raise ValueError("checkpoint signer change requires a separately reviewed rotation protocol")
            if checkpoint.sequence < previous.sequence:
                raise ValueError("checkpoint sequence rollback rejected")
            if checkpoint.sequence == previous.sequence:
                if checkpoint.event_hash != previous.event_hash:
                    raise ValueError("conflicting checkpoint at an existing sequence")
                return
            if checkpoint.event_hash == previous.event_hash:
                raise ValueError("advanced checkpoint must advance the event hash")
        self._checkpoints.append(checkpoint)

    def list_checkpoints(self) -> tuple[SignedAuditCheckpoint, ...]:
        return tuple(self._checkpoints)


class AuditAnchorStatus(str, Enum):
    MATCH = "match"
    MISSING_ARCHIVE_ANCHOR = "missing_archive_anchor"
    INVALID_ARCHIVE = "invalid_archive"
    STORE_CHAIN_INVALID = "store_chain_invalid"
    STORE_ROLLBACK = "store_rollback"
    STORE_AHEAD_OF_ANCHOR = "store_ahead_of_anchor"
    SAME_SEQUENCE_HASH_MISMATCH = "same_sequence_hash_mismatch"


@dataclass(frozen=True, slots=True)
class AuditAnchorVerification:
    status: AuditAnchorStatus
    store_sequence: int
    store_event_hash: str
    anchor_sequence: int | None
    anchor_event_hash: str | None

    @property
    def verified(self) -> bool:
        return self.status is AuditAnchorStatus.MATCH


def verify_store_against_archive(
    store,
    archive: CheckpointArchive,
    *,
    public_key_raw: bytes,
    expected_signer_id: str,
) -> AuditAnchorVerification:
    """Compare a valid local chain with the latest independently retained signed anchor."""
    events = store.list_audit_events()
    store_sequence = int(events[-1]["sequence"]) if events else 0
    store_hash = str(events[-1]["event_hash"]) if events else "GENESIS"

    def result(status: AuditAnchorStatus, anchor=None):
        return AuditAnchorVerification(
            status=status,
            store_sequence=store_sequence,
            store_event_hash=store_hash,
            anchor_sequence=anchor.sequence if anchor else None,
            anchor_event_hash=anchor.event_hash if anchor else None,
        )

    if not store.verify_audit_chain():
        return result(AuditAnchorStatus.STORE_CHAIN_INVALID)

    try:
        checkpoints = tuple(archive.list_checkpoints())
    except Exception:
        return result(AuditAnchorStatus.INVALID_ARCHIVE)
    if not checkpoints:
        return result(AuditAnchorStatus.MISSING_ARCHIVE_ANCHOR)

    previous = None
    for checkpoint in checkpoints:
        if not isinstance(checkpoint, SignedAuditCheckpoint):
            return result(AuditAnchorStatus.INVALID_ARCHIVE)
        if checkpoint.signer_id != expected_signer_id:
            return result(AuditAnchorStatus.INVALID_ARCHIVE)
        if not verify_audit_checkpoint(
            checkpoint,
            public_key_raw=public_key_raw,
            previous_checkpoint=previous,
        ):
            return result(AuditAnchorStatus.INVALID_ARCHIVE)
        previous = checkpoint

    anchor = checkpoints[-1]
    if store_sequence < anchor.sequence:
        return result(AuditAnchorStatus.STORE_ROLLBACK, anchor)
    if store_sequence > anchor.sequence:
        return result(AuditAnchorStatus.STORE_AHEAD_OF_ANCHOR, anchor)
    if store_hash != anchor.event_hash:
        return result(AuditAnchorStatus.SAME_SEQUENCE_HASH_MISMATCH, anchor)
    return result(AuditAnchorStatus.MATCH, anchor)

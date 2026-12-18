"""Detached Ed25519 checkpoints for exporting the evidence audit-chain head.

Private checkpoint keys are supplied by an external signer and are never persisted
by SQLiteEvidenceStore. Store the signed checkpoint outside the evidence database
to make privileged database rewrites detectable.
"""
from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone


def _utc(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("checkpoint timestamp must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
                      allow_nan=False).encode("utf-8")


@dataclass(frozen=True, slots=True)
class SignedAuditCheckpoint:
    sequence: int
    event_hash: str
    signer_id: str
    created_at_utc: str
    signature_b64: str

    def __post_init__(self) -> None:
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int) or self.sequence < 0:
            raise ValueError("checkpoint sequence must be a non-negative integer")
        if not isinstance(self.event_hash, str) or len(self.event_hash) != 64 and self.event_hash != "GENESIS":
            raise ValueError("checkpoint event_hash must be a SHA-256 digest or GENESIS")
        if not self.signer_id.strip() or not self.signature_b64.strip():
            raise ValueError("signer_id and signature are required")
        datetime.fromisoformat(self.created_at_utc.replace("Z", "+00:00"))


def checkpoint_payload(*, sequence: int, event_hash: str, signer_id: str,
                       created_at_utc: datetime) -> bytes:
    return _canonical({
        "domain": "omegaplus-evidence-audit-checkpoint-v1",
        "sequence": sequence,
        "event_hash": event_hash,
        "signer_id": signer_id,
        "created_at_utc": _utc(created_at_utc),
    })


def sign_audit_checkpoint(store, *, signer_id: str, private_key_raw: bytes,
                          created_at_utc: datetime) -> SignedAuditCheckpoint:
    """Sign a verified current chain head using a caller-held raw Ed25519 private key."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    if not signer_id.strip() or not isinstance(private_key_raw, bytes) or len(private_key_raw) != 32:
        raise ValueError("signer_id and a 32-byte Ed25519 private key are required")
    if not store.verify_audit_chain():
        raise ValueError("cannot checkpoint an invalid audit chain")
    events = store.list_audit_events()
    sequence = int(events[-1]["sequence"]) if events else 0
    event_hash = str(events[-1]["event_hash"]) if events else "GENESIS"
    payload = checkpoint_payload(sequence=sequence, event_hash=event_hash,
                                 signer_id=signer_id, created_at_utc=created_at_utc)
    signature = Ed25519PrivateKey.from_private_bytes(private_key_raw).sign(payload)
    return SignedAuditCheckpoint(sequence, event_hash, signer_id, _utc(created_at_utc),
                                 base64.b64encode(signature).decode("ascii"))


def verify_audit_checkpoint(checkpoint: SignedAuditCheckpoint, *, public_key_raw: bytes,
                            minimum_sequence: int = 0,
                            previous_checkpoint: SignedAuditCheckpoint | None = None) -> bool:
    """Verify signature and monotonic progression relative to a previously retained anchor."""
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    if not isinstance(public_key_raw, bytes) or len(public_key_raw) != 32:
        raise ValueError("Ed25519 public key must be 32 bytes")
    if checkpoint.sequence < minimum_sequence:
        return False
    if previous_checkpoint is not None:
        if checkpoint.sequence < previous_checkpoint.sequence:
            return False
        if checkpoint.sequence == previous_checkpoint.sequence and checkpoint.event_hash != previous_checkpoint.event_hash:
            return False
        if checkpoint.sequence > previous_checkpoint.sequence and checkpoint.event_hash == previous_checkpoint.event_hash:
            return False
        if checkpoint.signer_id != previous_checkpoint.signer_id:
            return False
    try:
        signature = base64.b64decode(checkpoint.signature_b64, validate=True)
        payload = checkpoint_payload(
            sequence=checkpoint.sequence, event_hash=checkpoint.event_hash,
            signer_id=checkpoint.signer_id,
            created_at_utc=datetime.fromisoformat(checkpoint.created_at_utc.replace("Z", "+00:00")),
        )
        Ed25519PublicKey.from_public_bytes(public_key_raw).verify(signature, payload)
        return True
    except (InvalidSignature, ValueError, TypeError):
        return False

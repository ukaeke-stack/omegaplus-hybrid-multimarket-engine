"""Detached signed checkpoints for independently retained audit-chain anchors.

Cryptographic signing is deliberately injected: production callers should use
an independently controlled KMS/HSM or Ed25519 service, not store private keys
beside the SQLite database. This module defines canonical bytes and verification.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import base64
import json
from typing import Callable

from .integrity_audit import IntegrityAuditLedger


SignBytes = Callable[[bytes], bytes]
VerifySignature = Callable[[str, str, bytes, bytes], bool]


@dataclass(frozen=True, slots=True)
class SignedAuditCheckpoint:
    schema_version: int
    ledger_id: str
    sequence: int
    head_hash: str
    issued_at_utc: str
    algorithm: str
    key_id: str
    signature_b64: str

    def __post_init__(self) -> None:
        if self.schema_version != 1:
            raise ValueError("unsupported checkpoint schema_version")
        for name in ("ledger_id", "head_hash", "algorithm", "key_id", "signature_b64"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int) or self.sequence < 0:
            raise ValueError("sequence must be a non-negative integer")
        parsed = datetime.fromisoformat(self.issued_at_utc.replace("Z", "+00:00"))
        if parsed.tzinfo is None or parsed.utcoffset() is None:
            raise ValueError("issued_at_utc must be timezone-aware")
        try:
            base64.b64decode(self.signature_b64, validate=True)
        except Exception as exc:
            raise ValueError("signature_b64 must be valid base64") from exc

    def payload(self) -> dict:
        return {
            "schema_version": self.schema_version,
            "ledger_id": self.ledger_id,
            "sequence": self.sequence,
            "head_hash": self.head_hash,
            "issued_at_utc": self.issued_at_utc,
            "algorithm": self.algorithm,
            "key_id": self.key_id,
        }

    def signing_bytes(self) -> bytes:
        return json.dumps(self.payload(), sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")

    def to_dict(self) -> dict:
        return {**self.payload(), "signature_b64": self.signature_b64}


def create_signed_checkpoint(
    ledger: IntegrityAuditLedger,
    *,
    ledger_id: str,
    key_id: str,
    algorithm: str,
    sign: SignBytes,
    issued_at_utc: datetime | None = None,
) -> SignedAuditCheckpoint:
    """Create a signed anchor; private-key custody remains with the signer."""
    if not isinstance(ledger, IntegrityAuditLedger) or not ledger.verify():
        raise ValueError("ledger must be a valid IntegrityAuditLedger")
    if not callable(sign):
        raise TypeError("sign must be callable")
    issued = issued_at_utc or datetime.now(timezone.utc)
    if issued.tzinfo is None or issued.utcoffset() is None:
        raise ValueError("issued_at_utc must be timezone-aware")
    normalized = issued.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    unsigned = SignedAuditCheckpoint(
        1, ledger_id, len(ledger.entries), ledger.head_hash, normalized,
        algorithm, key_id, base64.b64encode(b"placeholder").decode("ascii"),
    )
    signature = sign(unsigned.signing_bytes())
    if not isinstance(signature, bytes) or not signature:
        raise ValueError("signer must return non-empty signature bytes")
    return SignedAuditCheckpoint(
        1, ledger_id, len(ledger.entries), ledger.head_hash, normalized,
        algorithm, key_id, base64.b64encode(signature).decode("ascii"),
    )


def verify_signed_checkpoint(
    checkpoint: SignedAuditCheckpoint,
    ledger: IntegrityAuditLedger,
    *,
    ledger_id: str,
    verify_signature: VerifySignature,
) -> bool:
    """Verify signature and prove the checkpoint is an exact prefix anchor."""
    if not isinstance(checkpoint, SignedAuditCheckpoint):
        raise TypeError("checkpoint must be SignedAuditCheckpoint")
    if not isinstance(ledger, IntegrityAuditLedger) or not ledger.verify():
        return False
    if not callable(verify_signature):
        raise TypeError("verify_signature must be callable")
    if checkpoint.ledger_id != ledger_id or checkpoint.sequence > len(ledger.entries):
        return False
    actual_head = "genesis" if checkpoint.sequence == 0 else ledger.entries[checkpoint.sequence - 1].entry_hash
    if actual_head != checkpoint.head_hash:
        return False
    try:
        signature = base64.b64decode(checkpoint.signature_b64, validate=True)
        return verify_signature(
            checkpoint.key_id, checkpoint.algorithm, checkpoint.signing_bytes(), signature
        ) is True
    except Exception:
        return False

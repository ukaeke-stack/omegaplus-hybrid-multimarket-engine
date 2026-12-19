"""Detached signed checkpoints for independently retained audit-chain anchors.

Cryptographic signing is injected: production callers should use an independently
controlled KMS/HSM or signing service, never store private keys beside SQLite.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import base64
import json
from typing import Callable, Iterable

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
        if isinstance(self.schema_version, bool) or not isinstance(self.schema_version, int) or self.schema_version != 1:
            raise ValueError("unsupported checkpoint schema_version")
        for name in ("ledger_id", "head_hash", "algorithm", "key_id", "signature_b64"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be non-empty")
        if isinstance(self.sequence, bool) or not isinstance(self.sequence, int) or self.sequence < 0:
            raise ValueError("sequence must be a non-negative integer")
        if not isinstance(self.issued_at_utc, str) or not self.issued_at_utc.strip():
            raise ValueError("issued_at_utc must be a non-empty ISO-8601 string")
        try:
            parsed = datetime.fromisoformat(self.issued_at_utc.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("issued_at_utc must be a valid ISO-8601 timestamp") from exc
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

    def to_json(self) -> str:
        """Return a stable JSON envelope suitable for off-host retention."""
        return json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"), allow_nan=False)

    @classmethod
    def from_json(cls, serialized: str) -> "SignedAuditCheckpoint":
        """Parse a checkpoint envelope, rejecting duplicate and unknown fields."""
        if not isinstance(serialized, str):
            raise TypeError("serialized checkpoint must be a string")

        def reject_duplicate_keys(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate JSON field")
                result[key] = value
            return result

        try:
            payload = json.loads(serialized, object_pairs_hook=reject_duplicate_keys)
        except (json.JSONDecodeError, TypeError) as exc:
            raise ValueError("invalid checkpoint JSON") from exc
        expected = {
            "schema_version", "ledger_id", "sequence", "head_hash",
            "issued_at_utc", "algorithm", "key_id", "signature_b64",
        }
        if not isinstance(payload, dict) or set(payload) != expected:
            raise ValueError("checkpoint JSON fields do not match schema")
        return cls(**payload)


def create_signed_checkpoint(
    ledger: IntegrityAuditLedger, *, ledger_id: str, key_id: str, algorithm: str,
    sign: SignBytes, issued_at_utc: datetime | None = None,
) -> SignedAuditCheckpoint:
    """Create a signed anchor; private-key custody remains with the signer."""
    if not isinstance(ledger, IntegrityAuditLedger) or not ledger.verify():
        raise ValueError("ledger must be a valid IntegrityAuditLedger")
    if not callable(sign):
        raise TypeError("sign must be callable")
    issued = datetime.now(timezone.utc) if issued_at_utc is None else issued_at_utc
    if not isinstance(issued, datetime):
        raise TypeError("issued_at_utc must be a datetime")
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
    checkpoint: SignedAuditCheckpoint, ledger: IntegrityAuditLedger, *,
    ledger_id: str, verify_signature: VerifySignature,
) -> bool:
    """Verify signature and prove checkpoint is an exact prefix anchor."""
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
        return verify_signature(checkpoint.key_id, checkpoint.algorithm, checkpoint.signing_bytes(), signature) is True
    except Exception:
        return False


@dataclass(frozen=True, slots=True)
class CheckpointSeriesReport:
    valid: bool
    checkpoint_count: int
    issues: tuple[str, ...]


def verify_checkpoint_series(
    checkpoints: Iterable[SignedAuditCheckpoint], ledger: IntegrityAuditLedger, *,
    ledger_id: str, verify_signature: VerifySignature,
) -> CheckpointSeriesReport:
    """Reject rollback, duplicate anchors, timestamp regression and forked history."""
    ordered = tuple(checkpoints)
    issues: list[str] = []
    if not isinstance(ledger, IntegrityAuditLedger) or not ledger.verify():
        return CheckpointSeriesReport(False, len(ordered), ("audit_ledger_invalid",))
    previous_sequence = -1
    previous_issued: datetime | None = None
    for index, checkpoint in enumerate(ordered):
        if not isinstance(checkpoint, SignedAuditCheckpoint):
            issues.append("checkpoint_type_invalid")
            continue
        issued = datetime.fromisoformat(checkpoint.issued_at_utc.replace("Z", "+00:00"))
        if checkpoint.sequence <= previous_sequence:
            issues.append("checkpoint_sequence_not_increasing")
        if previous_issued is not None and issued < previous_issued:
            issues.append("checkpoint_timestamp_regressed")
        if not verify_signed_checkpoint(
            checkpoint, ledger, ledger_id=ledger_id, verify_signature=verify_signature
        ):
            issues.append("checkpoint_signature_or_anchor_invalid")
        previous_sequence = checkpoint.sequence
        previous_issued = issued
    return CheckpointSeriesReport(not issues, len(ordered), tuple(dict.fromkeys(issues)))


@dataclass(frozen=True, slots=True)
class ExpectedCheckpointReport:
    valid: bool
    expected_sequence: int
    observed_latest_sequence: int | None
    issues: tuple[str, ...]


def verify_expected_checkpoint(
    checkpoints: Iterable[SignedAuditCheckpoint],
    expected_checkpoint: SignedAuditCheckpoint,
    ledger: IntegrityAuditLedger, *,
    ledger_id: str,
    verify_signature: VerifySignature,
) -> ExpectedCheckpointReport:
    """Require the independently retained expected checkpoint to be present and latest.

    The expected envelope must come from a separately controlled retention
    boundary or trusted monitor. Passing a locally selected envelope does not
    create an independent trust anchor.
    """
    ordered = tuple(checkpoints)
    observed = ordered[-1].sequence if ordered and isinstance(
        ordered[-1], SignedAuditCheckpoint
    ) else None
    issues: list[str] = []
    if not isinstance(expected_checkpoint, SignedAuditCheckpoint):
        return ExpectedCheckpointReport(False, -1, observed, ("expected_checkpoint_type_invalid",))
    series = verify_checkpoint_series(
        ordered, ledger, ledger_id=ledger_id, verify_signature=verify_signature
    )
    issues.extend(series.issues)
    if not ordered:
        issues.append("checkpoint_history_empty")
    elif ordered[-1] != expected_checkpoint:
        issues.append("expected_checkpoint_missing_or_not_latest")
    if not verify_signed_checkpoint(
        expected_checkpoint, ledger, ledger_id=ledger_id,
        verify_signature=verify_signature,
    ):
        issues.append("expected_checkpoint_signature_or_anchor_invalid")
    if ordered and isinstance(ordered[-1], SignedAuditCheckpoint):
        if ordered[-1].sequence != expected_checkpoint.sequence:
            issues.append("expected_checkpoint_sequence_mismatch")
    return ExpectedCheckpointReport(
        not issues, expected_checkpoint.sequence, observed,
        tuple(dict.fromkeys(issues)),
    )

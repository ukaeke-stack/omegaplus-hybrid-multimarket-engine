"""Fail-closed recovery readiness checks for signed audit checkpoint archives.

This module verifies evidence only. It never restores, repairs, rewrites, or
mutates an audit ledger or checkpoint archive.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .integrity_audit import IntegrityAuditLedger
from .signed_audit_checkpoint import (
    ExpectedCheckpointReport,
    SignedAuditCheckpoint,
    VerifySignature,
    verify_expected_checkpoint,
)


@dataclass(frozen=True, slots=True)
class CheckpointRecoveryReport:
    """Deterministic result of validating a checkpoint archive for recovery."""

    ready: bool
    ledger_id: str
    ledger_sequence: int
    archive_count: int
    expected_sequence: int | None
    issues: tuple[str, ...]


def verify_checkpoint_recovery(
    checkpoints: Iterable[SignedAuditCheckpoint],
    expected_checkpoint: SignedAuditCheckpoint,
    ledger: IntegrityAuditLedger,
    *,
    ledger_id: str,
    verify_signature: VerifySignature,
) -> CheckpointRecoveryReport:
    """Verify archive history and require its independent anchor to cover ledger head.

    Recovery is ready only when the local audit ledger is valid, every archive
    checkpoint verifies in order, the independently retained expected checkpoint
    is present and latest, and that checkpoint anchors the complete current ledger.
    """
    if not isinstance(ledger, IntegrityAuditLedger):
        raise TypeError("ledger must be an IntegrityAuditLedger")
    if not isinstance(ledger_id, str) or not ledger_id.strip():
        raise ValueError("ledger_id must be non-empty")
    if not callable(verify_signature):
        raise TypeError("verify_signature must be callable")

    archive = tuple(checkpoints)
    issues: list[str] = []
    if not ledger.verify():
        issues.append("audit_ledger_invalid")

    expected_report: ExpectedCheckpointReport | None = None
    if isinstance(expected_checkpoint, SignedAuditCheckpoint):
        expected_report = verify_expected_checkpoint(
            archive,
            expected_checkpoint,
            ledger,
            ledger_id=ledger_id,
            verify_signature=verify_signature,
        )
        issues.extend(expected_report.issues)
        if expected_checkpoint.sequence != len(ledger.entries):
            issues.append("expected_checkpoint_does_not_cover_ledger_head")
        if expected_checkpoint.head_hash != ledger.head_hash:
            issues.append("expected_checkpoint_head_hash_mismatch")
    else:
        issues.append("expected_checkpoint_type_invalid")

    return CheckpointRecoveryReport(
        ready=not issues,
        ledger_id=ledger_id,
        ledger_sequence=len(ledger.entries),
        archive_count=len(archive),
        expected_sequence=(
            expected_report.expected_sequence if expected_report is not None else None
        ),
        issues=tuple(dict.fromkeys(issues)),
    )

"""Fail-closed contract for externally authenticated settlement evidence.

This module defines a verifier boundary only. It ships no trusted keys, provider
integration, cryptographic implementation, or implicit trust configuration.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Protocol, runtime_checkable


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class SettlementEvidence:
    order_id: str
    settlement_id: str
    source_id: str
    source_record_id: str
    source_reference: str
    payload_sha256: str
    key_id: str
    signature: str
    signed_at_utc: datetime

    def __post_init__(self) -> None:
        for field in ("order_id", "settlement_id", "source_id", "source_record_id",
                      "source_reference", "key_id", "signature"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if (not isinstance(self.payload_sha256, str) or len(self.payload_sha256) != 64
                or any(c not in "0123456789abcdef" for c in self.payload_sha256)):
            raise ValueError("payload_sha256 must be a lowercase SHA-256 hex digest")
        object.__setattr__(self, "signed_at_utc", _aware_utc(self.signed_at_utc, "signed_at_utc"))


@dataclass(frozen=True, slots=True)
class SettlementClaims:
    order_id: str
    settlement_id: str
    settlement_status: str
    observed_outcome: str | None
    scoreline: str | None
    settled_at_utc: datetime
    correction_of: str | None = None

    def canonical_payload(self) -> bytes:
        if self.settlement_status not in {"won", "lost", "void"}:
            raise ValueError("unsupported settlement status")
        payload = {
            "order_id": self.order_id,
            "settlement_id": self.settlement_id,
            "settlement_status": self.settlement_status,
            "observed_outcome": self.observed_outcome,
            "scoreline": self.scoreline,
            "settled_at_utc": _aware_utc(self.settled_at_utc, "settled_at_utc").isoformat(),
            "correction_of": self.correction_of,
        }
        return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")

    def digest(self) -> str:
        return hashlib.sha256(self.canonical_payload()).hexdigest()


@runtime_checkable
class SettlementEvidenceVerifier(Protocol):
    """Injected trust-root implementation; must verify signature and key validity."""

    def verify(self, evidence: SettlementEvidence, payload: bytes) -> bool: ...


def verify_settlement_evidence(
    claims: SettlementClaims,
    evidence: SettlementEvidence,
    verifier: SettlementEvidenceVerifier | None,
    *,
    expected_source_id: str,
    verified_at_utc: datetime,
) -> dict[str, object]:
    """Return an auditable verification result; absent/invalid verifiers fail closed."""
    verified_at = _aware_utc(verified_at_utc, "verified_at_utc")
    if not isinstance(claims, SettlementClaims) or not isinstance(evidence, SettlementEvidence):
        raise ValueError("claims and evidence must use their typed contracts")
    blockers: list[str] = []
    if not isinstance(expected_source_id, str) or not expected_source_id.strip():
        blockers.append("expected_source_identity_missing")
    elif evidence.source_id != expected_source_id:
        blockers.append("settlement_source_identity_mismatch")
    if evidence.order_id != claims.order_id or evidence.settlement_id != claims.settlement_id:
        blockers.append("settlement_evidence_identity_mismatch")
    payload = claims.canonical_payload()
    digest = hashlib.sha256(payload).hexdigest()
    if evidence.payload_sha256 != digest:
        blockers.append("settlement_payload_digest_mismatch")
    if evidence.signed_at_utc > verified_at:
        blockers.append("evidence_signed_in_future")
    if verifier is None or not isinstance(verifier, SettlementEvidenceVerifier):
        blockers.append("trusted_settlement_verifier_unavailable")
    elif not blockers:
        try:
            if verifier.verify(evidence, payload) is not True:
                blockers.append("settlement_signature_invalid")
        except Exception:
            blockers.append("settlement_signature_verification_error")
    return {
        "verified": not blockers,
        "blockers": blockers,
        "source_id": evidence.source_id,
        "source_record_id": evidence.source_record_id,
        "source_reference": evidence.source_reference,
        "key_id": evidence.key_id,
        "payload_sha256": digest,
        "signed_at_utc": evidence.signed_at_utc.isoformat(),
        "verified_at_utc": verified_at.isoformat(),
    }

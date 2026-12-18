"""Authenticated source-evidence verification with fail-closed trust decisions.

This module verifies detached Ed25519 signatures over canonical JSON payload bytes.
It intentionally contains no provider credentials, live provider adapters, or
trust-on-first-use behaviour. Trust keys must be provisioned out of band.
"""
from __future__ import annotations

import base64
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Protocol


class EvidenceStatus(str, Enum):
    RECEIVED = "received"
    AUTHENTICATED = "authenticated"
    INTEGRITY_VERIFIED = "integrity_verified"
    CHRONOLOGY_VERIFIED = "chronology_verified"
    QUARANTINED = "quarantined"
    REJECTED = "rejected"
    STALE = "stale"


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def canonical_payload_bytes(payload: object) -> bytes:
    """Canonical UTF-8 JSON representation; non-JSON and NaN values are rejected."""
    try:
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False,
            allow_nan=False,
        )
    except (TypeError, ValueError) as exc:
        raise ValueError("payload must be finite, JSON-serializable data") from exc
    return encoded.encode("utf-8")


@dataclass(frozen=True, slots=True)
class EvidenceEnvelope:
    evidence_id: str
    provider_id: str
    payload: object
    payload_sha256: str
    key_id: str
    signature_b64: str
    algorithm: str
    retrieved_at_utc: datetime
    published_at_utc: datetime | None = None
    effective_at_utc: datetime | None = None
    schema_version: str = "1"
    canonicalization: str = "omegaplus-json-c14n-v1"
    signature_scope: str = "payload-json-v1"

    def __post_init__(self) -> None:
        for field in ("evidence_id", "provider_id", "key_id", "signature_b64",
                      "schema_version", "canonicalization"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be non-empty")
        if self.algorithm != "Ed25519":
            raise ValueError("unsupported signature algorithm")
        if self.canonicalization != "omegaplus-json-c14n-v1":
            raise ValueError("unsupported canonicalization profile")
        if len(self.payload_sha256) != 64 or any(c not in "0123456789abcdef" for c in self.payload_sha256):
            raise ValueError("payload_sha256 must be a lowercase SHA-256 hex digest")
        _aware_utc(self.retrieved_at_utc, "retrieved_at_utc")
        if self.published_at_utc is not None:
            _aware_utc(self.published_at_utc, "published_at_utc")
        if self.effective_at_utc is not None:
            _aware_utc(self.effective_at_utc, "effective_at_utc")


@dataclass(frozen=True, slots=True)
class TrustedSigningKey:
    provider_id: str
    key_id: str
    public_key_b64: str
    valid_from_utc: datetime
    valid_until_utc: datetime
    revoked_at_utc: datetime | None = None
    provenance: str = ""
    allowed_signature_scopes: tuple[str, ...] = ("payload-json-v1",)

    def __post_init__(self) -> None:
        if not self.provider_id.strip() or not self.key_id.strip() or not self.provenance.strip():
            raise ValueError("provider_id, key_id and provenance must be non-empty")
        start = _aware_utc(self.valid_from_utc, "valid_from_utc")
        end = _aware_utc(self.valid_until_utc, "valid_until_utc")
        if end <= start:
            raise ValueError("key validity window is invalid")
        if self.revoked_at_utc is not None:
            _aware_utc(self.revoked_at_utc, "revoked_at_utc")
        try:
            key = base64.b64decode(self.public_key_b64, validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError("public_key_b64 must be valid base64") from exc
        if len(key) != 32:
            raise ValueError("Ed25519 public keys must be 32 bytes")
        if not self.allowed_signature_scopes or any(scope not in ("payload-json-v1", "provider-bound-json-v1") for scope in self.allowed_signature_scopes):
            raise ValueError("allowed_signature_scopes contains an unsupported scope")


@dataclass(frozen=True, slots=True)
class VerificationPolicy:
    policy_version: str = "source-evidence-v1"
    max_publication_age_seconds: int = 7 * 24 * 60 * 60
    max_future_clock_skew_seconds: int = 300

    def __post_init__(self) -> None:
        if not self.policy_version.strip():
            raise ValueError("policy_version must be non-empty")
        for field in ("max_publication_age_seconds", "max_future_clock_skew_seconds"):
            value = getattr(self, field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{field} must be a non-negative integer")


@dataclass(frozen=True, slots=True)
class VerificationAudit:
    evidence_id: str
    provider_id: str
    payload_sha256: str
    key_id: str
    policy_version: str
    verifier_version: str
    decided_at_utc: datetime
    status: EvidenceStatus
    reason_code: str


class SignatureVerifier(Protocol):
    def verify(self, public_key: bytes, signature: bytes, message: bytes) -> bool: ...


class Ed25519Verifier:
    """Uses the maintained 'cryptography' package; no handwritten crypto."""

    def verify(self, public_key: bytes, signature: bytes, message: bytes) -> bool:
        try:
            from cryptography.exceptions import InvalidSignature
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
        except ImportError as exc:
            raise RuntimeError(
                "Ed25519 verification requires the 'cryptography' package"
            ) from exc
        try:
            Ed25519PublicKey.from_public_bytes(public_key).verify(signature, message)
            return True
        except (InvalidSignature, ValueError):
            return False


class AuditSink(Protocol):
    def append_audit(self, event: VerificationAudit, *, trust_registry_version: str) -> None: ...


def signature_message(envelope: EvidenceEnvelope) -> bytes:
    """Return exact signed bytes for the declared signature scope."""
    payload = canonical_payload_bytes(envelope.payload)
    if envelope.signature_scope == "payload-json-v1":
        return payload
    if envelope.signature_scope == "provider-bound-json-v1":
        return canonical_payload_bytes({
            "domain": "omegaplus-source-evidence-v1",
            "provider_id": envelope.provider_id,
            "key_id": envelope.key_id,
            "schema_version": envelope.schema_version,
            "canonicalization": envelope.canonicalization,
            "payload_sha256": hashlib.sha256(payload).hexdigest(),
        })
    raise ValueError("unsupported signature scope")


class EvidenceVerifier:
    """Deterministic verifier; failures are quarantined and auditable."""

    def __init__(
        self,
        keys: tuple[TrustedSigningKey, ...] | list[TrustedSigningKey],
        *,
        policy: VerificationPolicy | None = None,
        signature_verifier: SignatureVerifier | None = None,
        verifier_version: str = "evidence-verifier/1",
        trust_registry_version: str = "trust-registry/1",
        audit_sink: AuditSink | None = None,
    ) -> None:
        self._keys = {(key.provider_id, key.key_id): key for key in keys}
        if len(self._keys) != len(keys):
            raise ValueError("duplicate provider/key identifier in trust registry")
        self.policy = policy or VerificationPolicy()
        self._signature_verifier = signature_verifier or Ed25519Verifier()
        if not verifier_version.strip():
            raise ValueError("verifier_version must be non-empty")
        self.verifier_version = verifier_version
        if not trust_registry_version.strip():
            raise ValueError("trust_registry_version must be non-empty")
        self.trust_registry_version = trust_registry_version
        self._audit_sink = audit_sink
        self._audit: list[VerificationAudit] = []
        self._seen: dict[str, str] = {}

    @property
    def audit_events(self) -> tuple[VerificationAudit, ...]:
        return tuple(self._audit)

    def verify(self, envelope: EvidenceEnvelope, *, now_utc: datetime) -> VerificationAudit:
        now = _aware_utc(now_utc, "now_utc")
        retrieved = _aware_utc(envelope.retrieved_at_utc, "retrieved_at_utc")
        status, reason = EvidenceStatus.QUARANTINED, "verification_failed"

        prior_digest = self._seen.get(envelope.evidence_id)
        if prior_digest is not None:
            reason = "duplicate_evidence_id" if prior_digest == envelope.payload_sha256 else "evidence_id_collision"
            status = EvidenceStatus.REJECTED if prior_digest != envelope.payload_sha256 else EvidenceStatus.QUARANTINED
            return self._record(envelope, now, status, reason)

        key = self._keys.get((envelope.provider_id, envelope.key_id))
        if key is None:
            return self._record(envelope, now, status, "unknown_signing_key")
        if key.revoked_at_utc is not None and now >= _aware_utc(key.revoked_at_utc, "revoked_at_utc"):
            return self._record(envelope, now, status, "signing_key_revoked")
        if not (_aware_utc(key.valid_from_utc, "valid_from_utc") <= now < _aware_utc(key.valid_until_utc, "valid_until_utc")):
            return self._record(envelope, now, status, "signing_key_outside_validity_window")
        if retrieved > now:
            return self._record(envelope, now, status, "retrieval_timestamp_in_future")
        if envelope.signature_scope not in key.allowed_signature_scopes:
            return self._record(envelope, now, status, "signature_scope_not_authorized")

        try:
            payload_bytes = canonical_payload_bytes(envelope.payload)
        except ValueError:
            return self._record(envelope, now, EvidenceStatus.REJECTED, "invalid_payload")
        digest = hashlib.sha256(payload_bytes).hexdigest()
        if digest != envelope.payload_sha256:
            return self._record(envelope, now, status, "payload_digest_mismatch")

        try:
            signature = base64.b64decode(envelope.signature_b64, validate=True)
            public_key = base64.b64decode(key.public_key_b64, validate=True)
        except (ValueError, TypeError):
            return self._record(envelope, now, EvidenceStatus.REJECTED, "malformed_signature_material")
        try:
            signed_message = signature_message(envelope)
        except ValueError:
            return self._record(envelope, now, EvidenceStatus.REJECTED, "unsupported_signature_scope")
        if not self._signature_verifier.verify(public_key, signature, signed_message):
            return self._record(envelope, now, status, "invalid_signature")

        if envelope.published_at_utc is not None:
            published = _aware_utc(envelope.published_at_utc, "published_at_utc")
            if published > now + timedelta(seconds=self.policy.max_future_clock_skew_seconds):
                return self._record(envelope, now, status, "publication_timestamp_in_future")
            if (now - published).total_seconds() > self.policy.max_publication_age_seconds:
                return self._record(envelope, now, EvidenceStatus.STALE, "publication_stale")
            if published > retrieved:
                return self._record(envelope, now, status, "published_after_retrieval")
        if envelope.effective_at_utc is not None:
            effective = _aware_utc(envelope.effective_at_utc, "effective_at_utc")
            if effective > now:
                return self._record(envelope, now, status, "effective_timestamp_in_future")

        self._seen[envelope.evidence_id] = envelope.payload_sha256
        return self._record(envelope, now, EvidenceStatus.CHRONOLOGY_VERIFIED, "verified")

    def _record(self, envelope, now, status, reason):
        event = VerificationAudit(
            evidence_id=envelope.evidence_id, provider_id=envelope.provider_id,
            payload_sha256=envelope.payload_sha256, key_id=envelope.key_id,
            policy_version=self.policy.policy_version, verifier_version=self.verifier_version,
            decided_at_utc=now, status=status, reason_code=reason,
        )
        self._audit.append(event)
        if self._audit_sink is not None:
            self._audit_sink.append_audit(event, trust_registry_version=self.trust_registry_version)
        return event

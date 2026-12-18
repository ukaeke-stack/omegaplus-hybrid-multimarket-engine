"""Timestamp-bound HMAC verification for provider final-result payloads.

This verifier authenticates bytes against explicitly configured local key material.
It does not independently establish provider identity; source-to-key authorization
and key registry provisioning remain operator responsibilities.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json


@dataclass(frozen=True, slots=True)
class HMACSigningKey:
    source_id: str
    key_id: str
    secret: bytes
    valid_from_utc: datetime
    valid_until_utc: datetime
    revoked_at_utc: datetime | None = None
    provenance: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.source_id, str) or not self.source_id.strip():
            raise ValueError("source_id must be non-empty")
        if not isinstance(self.key_id, str) or not self.key_id.strip():
            raise ValueError("key_id must be non-empty")
        if not isinstance(self.secret, bytes) or len(self.secret) < 32:
            raise ValueError("HMAC secrets must contain at least 32 bytes")
        for name in ("valid_from_utc", "valid_until_utc"):
            value = getattr(self, name)
            if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
                raise ValueError(f"{name} must be timezone-aware")
        if self.valid_until_utc.astimezone(timezone.utc) <= self.valid_from_utc.astimezone(timezone.utc):
            raise ValueError("HMAC key validity window is invalid")
        if self.revoked_at_utc is not None and (
            not isinstance(self.revoked_at_utc, datetime)
            or self.revoked_at_utc.tzinfo is None
            or self.revoked_at_utc.utcoffset() is None
        ):
            raise ValueError("revoked_at_utc must be timezone-aware")
        if not isinstance(self.provenance, str) or not self.provenance.strip():
            raise ValueError("key provenance must be non-empty")


@dataclass(frozen=True, slots=True)
class VerifiedResultEvidence:
    source_id: str
    key_id: str
    timestamp: str
    received_at_utc: datetime
    raw_body: bytes
    payload: object
    payload_sha256: str
    signature_algorithm: str = "hmac-sha256"
    verification: str = "verified"
    key_registry_version: str | None = None


class HMACResultEvidenceVerifier:
    """Verify HMAC-SHA256 over timestamp + dot + raw_body.

    Legacy dict keyrings remain supported but are explicitly unversioned. Versioned
    keyrings use HMACSigningKey records and require an operator-assigned version.
    """

    def __init__(self, keys, max_clock_skew_seconds: int = 300,
                 key_registry_version: str | None = None):
        if isinstance(keys, dict):
            if not keys:
                raise ValueError("at least one configured HMAC key is required")
            if key_registry_version is not None and (
                not isinstance(key_registry_version, str) or not key_registry_version.strip()
            ):
                raise ValueError("key_registry_version must be non-empty when supplied")
            normalized = {}
            for identity, secret in keys.items():
                if not isinstance(identity, tuple) or len(identity) != 2:
                    raise ValueError("key identifiers must be (source_id, key_id) tuples")
                source_id, key_id = identity
                if not isinstance(source_id, str) or not source_id.strip() or not isinstance(key_id, str) or not key_id.strip():
                    raise ValueError("source_id and key_id must be non-empty")
                if not isinstance(secret, bytes) or len(secret) < 32:
                    raise ValueError("HMAC secrets must contain at least 32 bytes")
                normalized[(source_id.strip(), key_id.strip())] = (secret, None)
        else:
            material = tuple(keys)
            if not material or any(not isinstance(item, HMACSigningKey) for item in material):
                raise ValueError("versioned keyring must contain HMACSigningKey records")
            if not isinstance(key_registry_version, str) or not key_registry_version.strip():
                raise ValueError("versioned HMAC keyrings require key_registry_version")
            normalized = {}
            for item in material:
                identity = (item.source_id.strip(), item.key_id.strip())
                if identity in normalized:
                    raise ValueError("duplicate source/key identity in HMAC keyring")
                normalized[identity] = (item.secret, item)
        if isinstance(max_clock_skew_seconds, bool) or not isinstance(max_clock_skew_seconds, int) or max_clock_skew_seconds < 0:
            raise ValueError("max_clock_skew_seconds must be a non-negative integer")
        self._keys = normalized
        self.max_clock_skew_seconds = max_clock_skew_seconds
        self.key_registry_version = key_registry_version

    def verify(self, *, source_id: str, key_id: str, timestamp: str,
               signature_hex: str, raw_body: bytes, now: datetime) -> VerifiedResultEvidence:
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("source_id must be non-empty")
        if not isinstance(key_id, str) or not key_id.strip():
            raise ValueError("key_id must be non-empty")
        if not isinstance(timestamp, str) or not timestamp.isdigit():
            raise ValueError("timestamp must be a Unix epoch-seconds string")
        if not isinstance(raw_body, bytes) or not raw_body:
            raise ValueError("raw_body must be non-empty bytes")
        if not isinstance(now, datetime) or now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        try:
            signed_at = datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
        except (ValueError, OverflowError, OSError) as exc:
            raise ValueError("timestamp is outside the supported range") from exc
        now_utc = now.astimezone(timezone.utc)
        if abs((now_utc - signed_at).total_seconds()) > self.max_clock_skew_seconds:
            raise PermissionError("result evidence timestamp is outside the allowed clock-skew window")
        configured = self._keys.get((source_id.strip(), key_id.strip()))
        if configured is None:
            raise PermissionError("unknown result evidence signing key")
        secret, metadata = configured
        if metadata is not None:
            start = metadata.valid_from_utc.astimezone(timezone.utc)
            end = metadata.valid_until_utc.astimezone(timezone.utc)
            if not start <= signed_at < end:
                raise PermissionError("result evidence signing key is outside its validity window")
            if metadata.revoked_at_utc is not None and now_utc >= metadata.revoked_at_utc.astimezone(timezone.utc):
                raise PermissionError("result evidence signing key is revoked")
        if not isinstance(signature_hex, str) or len(signature_hex) != 64:
            raise PermissionError("invalid HMAC signature encoding")
        message = timestamp.encode("ascii") + b"." + raw_body
        expected = hmac.new(secret, message, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature_hex.lower()):
            raise PermissionError("result evidence HMAC verification failed")
        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("authenticated result payload must be valid UTF-8 JSON") from exc
        return VerifiedResultEvidence(
            source_id=source_id.strip(), key_id=key_id.strip(), timestamp=timestamp,
            received_at_utc=now_utc, raw_body=raw_body, payload=payload,
            payload_sha256=hashlib.sha256(raw_body).hexdigest(),
            key_registry_version=self.key_registry_version,
        )

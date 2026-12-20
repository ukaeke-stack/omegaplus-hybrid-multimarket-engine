"""Authenticated result-provider payload verification.

HMAC verification establishes payload integrity and possession of a configured
shared key. It does not independently prove provider identity or data truth.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import hmac


_VERIFICATION_SEAL = object()


@dataclass(frozen=True, slots=True)
class VerifiedResultPayload:
    """Immutable envelope returned only after successful signature verification."""

    source_id: str
    key_id: str
    timestamp: str
    raw_body: bytes
    sha256: str
    signature_hex: str
    verified_at_utc: datetime
    verification_method: str = "hmac-sha256"
    _verification_seal: object = field(default=None, repr=False, compare=False)

    def has_valid_verification_seal(self) -> bool:
        return (
            self._verification_seal is _VERIFICATION_SEAL
            and isinstance(self.raw_body, bytes)
            and isinstance(self.sha256, str)
            and hmac.compare_digest(hashlib.sha256(self.raw_body).hexdigest(), self.sha256)
            and isinstance(self.signature_hex, str)
            and len(self.signature_hex) == 64
        )


class HMACResultEvidenceVerifier:
    """Verify timestamped HMAC-SHA256 provider payloads using configured keys."""

    def __init__(
        self,
        keys: dict[tuple[str, str], bytes],
        *,
        max_age_seconds: int = 300,
        max_future_skew_seconds: int = 60,
    ) -> None:
        if not isinstance(keys, dict) or not keys:
            raise ValueError("at least one provider signing key is required")
        normalized: dict[tuple[str, str], bytes] = {}
        for identity, secret in keys.items():
            if (
                not isinstance(identity, tuple)
                or len(identity) != 2
                or any(not isinstance(part, str) or not part.strip() for part in identity)
            ):
                raise ValueError("key identities must be (source_id, key_id) pairs")
            if not isinstance(secret, bytes) or len(secret) < 32:
                raise ValueError("HMAC secrets must contain at least 32 bytes")
            normalized[(identity[0].strip(), identity[1].strip())] = secret
        if isinstance(max_age_seconds, bool) or not isinstance(max_age_seconds, int) or max_age_seconds < 1:
            raise ValueError("max_age_seconds must be a positive integer")
        if isinstance(max_future_skew_seconds, bool) or not isinstance(max_future_skew_seconds, int) or max_future_skew_seconds < 0:
            raise ValueError("max_future_skew_seconds must be a non-negative integer")
        self._keys = normalized
        self.max_age_seconds = max_age_seconds
        self.max_future_skew_seconds = max_future_skew_seconds

    def verify(
        self,
        *,
        source_id: str,
        key_id: str,
        timestamp: str,
        signature_hex: str,
        raw_body: bytes,
        now: datetime | None = None,
    ) -> VerifiedResultPayload:
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("source_id must be non-empty")
        if not isinstance(key_id, str) or not key_id.strip():
            raise ValueError("key_id must be non-empty")
        if not isinstance(timestamp, str) or not timestamp.isdigit():
            raise ValueError("timestamp must be a Unix-seconds integer string")
        if not isinstance(signature_hex, str) or len(signature_hex) != 64:
            raise PermissionError("invalid result signature")
        try:
            supplied = bytes.fromhex(signature_hex)
        except ValueError as exc:
            raise PermissionError("invalid result signature") from exc
        if not isinstance(raw_body, bytes):
            raise ValueError("raw_body must be bytes")
        current = now or datetime.now(timezone.utc)
        if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("now must be timezone-aware")
        current = current.astimezone(timezone.utc)
        try:
            signed_at = datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError("timestamp is outside the supported range") from exc
        age = (current - signed_at).total_seconds()
        if age > self.max_age_seconds or age < -self.max_future_skew_seconds:
            raise PermissionError("result signature timestamp is outside the allowed window")
        secret = self._keys.get((source_id.strip(), key_id.strip()))
        if secret is None:
            raise PermissionError("unknown result signing key")
        expected = hmac.new(
            secret, timestamp.encode("ascii") + b"." + raw_body, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(expected, supplied):
            raise PermissionError("result signature verification failed")
        return VerifiedResultPayload(
            source_id=source_id.strip(),
            key_id=key_id.strip(),
            timestamp=timestamp,
            raw_body=raw_body,
            sha256=hashlib.sha256(raw_body).hexdigest(),
            signature_hex=signature_hex.lower(),
            verified_at_utc=current,
            _verification_seal=_VERIFICATION_SEAL,
        )


    def verify_persisted_evidence(
        self,
        *,
        source_id: str,
        key_id: str,
        timestamp: str,
        signature_hex: str,
        raw_body: bytes,
        verified_at_utc: datetime | None = None,
    ) -> VerifiedResultPayload:
        """Recheck a stored HMAC envelope without reapplying capture-time freshness.

        The signed timestamp is still authenticated. Freshness must have been
        enforced when the response was first ingested; replay-age checks are not
        meaningful when auditing an immutable historical record after restart.
        """
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("source_id must be non-empty")
        if not isinstance(key_id, str) or not key_id.strip():
            raise ValueError("key_id must be non-empty")
        if not isinstance(timestamp, str) or not timestamp.isdigit():
            raise ValueError("timestamp must be a Unix-seconds integer string")
        if not isinstance(raw_body, bytes):
            raise ValueError("raw_body must be bytes")
        if not isinstance(signature_hex, str) or len(signature_hex) != 64:
            raise PermissionError("invalid persisted result signature")
        try:
            supplied = bytes.fromhex(signature_hex)
            datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
        except (ValueError, OverflowError, OSError) as exc:
            raise PermissionError("invalid persisted result signature or timestamp") from exc
        secret = self._keys.get((source_id.strip(), key_id.strip()))
        if secret is None:
            raise PermissionError("unknown persisted result signing key")
        expected = hmac.new(
            secret, timestamp.encode("ascii") + b"." + raw_body, hashlib.sha256
        ).digest()
        if not hmac.compare_digest(expected, supplied):
            raise PermissionError("persisted result signature verification failed")
        current = verified_at_utc or datetime.now(timezone.utc)
        if not isinstance(current, datetime) or current.tzinfo is None or current.utcoffset() is None:
            raise ValueError("verified_at_utc must be timezone-aware")
        return VerifiedResultPayload(
            source_id=source_id.strip(),
            key_id=key_id.strip(),
            timestamp=timestamp,
            raw_body=raw_body,
            sha256=hashlib.sha256(raw_body).hexdigest(),
            signature_hex=signature_hex.lower(),
            verified_at_utc=current.astimezone(timezone.utc),
            _verification_seal=_VERIFICATION_SEAL,
        )

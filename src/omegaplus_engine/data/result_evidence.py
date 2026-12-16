"""Authenticate provider-supplied result payloads before canonical parsing.

The verifier supports providers that document an HMAC-SHA256 response-signing
contract. It is not a generic HTTP client: provider-specific adapters must
perform TLS-protected acquisition, validate HTTP status/content type, map the
provider fixture schema, and apply provider terms.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json
import re
from typing import Any, Mapping

_SIGNATURE_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("provider payload contains a duplicate JSON key")
        result[key] = value
    return result


@dataclass(frozen=True, slots=True)
class VerifiedProviderPayload:
    """Authenticated raw provider payload and immutable provenance metadata."""

    source_id: str
    key_id: str
    provider_timestamp: datetime
    verified_at_utc: datetime
    payload_sha256: str
    payload: Mapping[str, Any]


class HMACResultEvidenceVerifier:
    """Verify signed provider payloads using explicitly provisioned HMAC keys.

    Signature input is ASCII Unix timestamp, a literal dot, then exact raw
    response bytes: timestamp + b"." + raw_body. The provider must document
    and implement this exact contract. Secrets are supplied by the caller.
    """

    def __init__(
        self,
        keys: Mapping[tuple[str, str], bytes],
        *,
        tolerance_seconds: int = 300,
        max_body_bytes: int = 2_000_000,
    ) -> None:
        if not isinstance(keys, Mapping) or not keys:
            raise ValueError("at least one provider signing key must be configured")
        normalized: dict[tuple[str, str], bytes] = {}
        for identity, secret in keys.items():
            if (
                not isinstance(identity, tuple) or len(identity) != 2
                or any(not isinstance(part, str) or not part.strip() for part in identity)
            ):
                raise ValueError("key identities must be (source_id, key_id) string pairs")
            if not isinstance(secret, bytes) or len(secret) < 32:
                raise ValueError("provider signing keys must contain at least 32 bytes")
            normalized[(identity[0].strip(), identity[1].strip())] = secret
        if isinstance(tolerance_seconds, bool) or not isinstance(tolerance_seconds, int) or tolerance_seconds < 1:
            raise ValueError("tolerance_seconds must be a positive integer")
        if isinstance(max_body_bytes, bool) or not isinstance(max_body_bytes, int) or max_body_bytes < 1:
            raise ValueError("max_body_bytes must be a positive integer")
        self._keys = normalized
        self.tolerance_seconds = tolerance_seconds
        self.max_body_bytes = max_body_bytes

    def verify(
        self,
        *,
        source_id: str,
        key_id: str,
        timestamp: str,
        signature_hex: str,
        raw_body: bytes,
        now: datetime | None = None,
    ) -> VerifiedProviderPayload:
        """Authenticate exact response bytes and reject stale or malformed evidence."""
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("source_id must be non-empty")
        if not isinstance(key_id, str) or not key_id.strip():
            raise ValueError("key_id must be non-empty")
        identity = (source_id.strip(), key_id.strip())
        secret = self._keys.get(identity)
        if secret is None:
            raise PermissionError("provider signing identity is not trusted")
        if not isinstance(timestamp, str) or not timestamp.isascii() or not timestamp.isdigit():
            raise ValueError("provider timestamp must be Unix epoch seconds")
        if not isinstance(signature_hex, str) or not _SIGNATURE_RE.fullmatch(signature_hex):
            raise ValueError("provider signature must be a 32-byte hexadecimal HMAC")
        if not isinstance(raw_body, bytes) or not raw_body:
            raise ValueError("raw provider response body must be non-empty bytes")
        if len(raw_body) > self.max_body_bytes:
            raise ValueError("provider response body exceeds configured size limit")

        try:
            provider_time = datetime.fromtimestamp(int(timestamp), tz=timezone.utc)
        except (OverflowError, OSError, ValueError) as exc:
            raise ValueError("provider timestamp is outside the supported range") from exc
        verified_at = _utc(now or datetime.now(timezone.utc), "now")
        if abs((verified_at - provider_time).total_seconds()) > self.tolerance_seconds:
            raise PermissionError("provider result signature timestamp is outside the accepted window")

        signed = timestamp.encode("ascii") + b"." + raw_body
        expected = hmac.new(secret, signed, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, signature_hex.lower()):
            raise PermissionError("provider result signature verification failed")

        try:
            payload = json.loads(raw_body.decode("utf-8"), object_pairs_hook=_unique_object)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("authenticated provider payload must be valid UTF-8 JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("authenticated provider payload must be a JSON object")

        return VerifiedProviderPayload(
            source_id=identity[0],
            key_id=identity[1],
            provider_timestamp=provider_time,
            verified_at_utc=verified_at,
            payload_sha256="sha256:" + hashlib.sha256(raw_body).hexdigest(),
            payload=payload,
        )

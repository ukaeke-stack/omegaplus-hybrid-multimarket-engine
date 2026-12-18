"""Timestamp-bound HMAC verification for provider final-result payloads.

This verifier authenticates bytes against an explicitly configured local key
ring. It does not establish provider identity by itself: key provisioning and
source-to-key authorization remain operator responsibilities.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import hmac
import json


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


class HMACResultEvidenceVerifier:
    """Verify HMAC-SHA256 over timestamp + dot + raw_body."""

    def __init__(self, keys: dict[tuple[str, str], bytes], max_clock_skew_seconds: int = 300):
        if not isinstance(keys, dict) or not keys:
            raise ValueError("at least one configured HMAC key is required")
        normalized = {}
        for identity, secret in keys.items():
            if not isinstance(identity, tuple) or len(identity) != 2:
                raise ValueError("key identifiers must be (source_id, key_id) tuples")
            source_id, key_id = identity
            if not isinstance(source_id, str) or not source_id.strip() or not isinstance(key_id, str) or not key_id.strip():
                raise ValueError("source_id and key_id must be non-empty")
            if not isinstance(secret, bytes) or len(secret) < 32:
                raise ValueError("HMAC secrets must contain at least 32 bytes")
            normalized[(source_id.strip(), key_id.strip())] = secret
        if isinstance(max_clock_skew_seconds, bool) or not isinstance(max_clock_skew_seconds, int) or max_clock_skew_seconds < 0:
            raise ValueError("max_clock_skew_seconds must be a non-negative integer")
        self._keys = normalized
        self.max_clock_skew_seconds = max_clock_skew_seconds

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
        skew = abs((now_utc - signed_at).total_seconds())
        if skew > self.max_clock_skew_seconds:
            raise PermissionError("result evidence timestamp is outside the allowed clock-skew window")
        secret = self._keys.get((source_id.strip(), key_id.strip()))
        if secret is None:
            raise PermissionError("unknown result evidence signing key")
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
        )

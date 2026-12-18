"""Ed25519 verification for provider response envelopes."""
from __future__ import annotations
import base64
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Iterable
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from .provider_response_trust import ProviderResponseEnvelope

@dataclass(frozen=True)
class TrustedProviderKey:
    key_id: str
    provider_id: str
    public_key: bytes
    revoked: bool = False

def canonical_provider_response(envelope: ProviderResponseEnvelope) -> bytes:
    """Versioned deterministic bytes binding every security-relevant envelope field."""
    if not isinstance(envelope, ProviderResponseEnvelope):
        raise TypeError("invalid provider response envelope")
    for value in (envelope.request_id, envelope.nonce, envelope.market_id,
                  envelope.provider_id, envelope.key_id):
        if not isinstance(value, str) or not value.strip():
            raise ValueError("envelope identifiers must be non-empty")
    if not isinstance(envelope.response_body, bytes) or not envelope.response_body:
        raise ValueError("response body must be non-empty bytes")
    def ts(value: datetime) -> str:
        if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timestamps must be timezone-aware")
        return value.astimezone(timezone.utc).isoformat(timespec="microseconds")
    payload = {
        "version": 1, "algorithm": "Ed25519", "key_id": envelope.key_id,
        "request_id": envelope.request_id, "nonce": envelope.nonce,
        "market_id": envelope.market_id, "provider_id": envelope.provider_id,
        "issued_at": ts(envelope.issued_at), "expires_at": ts(envelope.expires_at),
        "response_body_b64": base64.b64encode(envelope.response_body).decode("ascii"),
    }
    return json.dumps(payload, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=True).encode("ascii")

class Ed25519ProviderResponseAuthenticator:
    """Provider-scoped allowlist verifier; algorithm is pinned, never negotiated."""
    def __init__(self, trusted_keys: Iterable[TrustedProviderKey]) -> None:
        self._keys: dict[str, TrustedProviderKey] = {}
        for entry in trusted_keys:
            if not isinstance(entry, TrustedProviderKey):
                raise TypeError("trusted key entries must be TrustedProviderKey")
            if not isinstance(entry.key_id, str) or not entry.key_id.strip():
                raise ValueError("key id must be non-empty")
            if not isinstance(entry.provider_id, str) or not entry.provider_id.strip():
                raise ValueError("provider id must be non-empty")
            if not isinstance(entry.public_key, bytes) or len(entry.public_key) != 32:
                raise ValueError("Ed25519 public key must be exactly 32 bytes")
            if entry.key_id in self._keys:
                raise ValueError("duplicate trusted key id")
            self._keys[entry.key_id] = entry

    def verify(self, envelope: ProviderResponseEnvelope, *,
               expected_provider_id: str) -> bool:
        if not isinstance(envelope, ProviderResponseEnvelope):
            return False
        key = self._keys.get(envelope.key_id)
        if (key is None or key.revoked or key.provider_id != expected_provider_id
                or envelope.provider_id != expected_provider_id):
            return False
        try:
            Ed25519PublicKey.from_public_bytes(key.public_key).verify(
                envelope.signature, canonical_provider_response(envelope))
        except (InvalidSignature, TypeError, ValueError):
            return False
        return True

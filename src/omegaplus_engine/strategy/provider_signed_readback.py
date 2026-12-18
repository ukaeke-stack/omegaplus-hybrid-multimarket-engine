"""Cryptographic provider readback verifier with durable replay protection."""
from __future__ import annotations
import base64
import json
from datetime import datetime
from typing import Callable, Mapping
from .provider_replay_protection import ReplayProtectionStore
from .provider_response_signature import Ed25519ProviderResponseAuthenticator
from .provider_response_trust import ProviderResponseEnvelope, ProviderResponseTrustBoundary

class Ed25519ProviderReadbackVerifier:
    """Verify signed readback claims against a registered request challenge."""
    def __init__(self, *, authenticator: Ed25519ProviderResponseAuthenticator,
                 replay_store: ReplayProtectionStore, provider_id: str,
                 challenge_lookup: Callable[[str, str], tuple[str, str]]) -> None:
        if not isinstance(provider_id, str) or not provider_id.strip():
            raise ValueError("provider_id must be non-empty")
        if not callable(challenge_lookup):
            raise TypeError("challenge_lookup must be callable")
        self.provider_id = provider_id
        self.challenge_lookup = challenge_lookup
        self.boundary = ProviderResponseTrustBoundary(
            authenticator=authenticator, replay_store=replay_store)

    @staticmethod
    def _decode(value: object) -> bytes:
        if not isinstance(value, str) or not value:
            raise ValueError("base64 field must be non-empty text")
        try:
            result = base64.b64decode(value, validate=True)
        except (ValueError, TypeError) as exc:
            raise ValueError("invalid base64 field") from exc
        if not result:
            raise ValueError("base64 field decoded empty")
        return result

    def verify(self, readback: Mapping[str, object], *, expected_market_id: str) -> bool:
        if not isinstance(readback, Mapping):
            return False
        try:
            signed = readback.get("signed_envelope")
            if not isinstance(signed, Mapping):
                return False
            body = self._decode(signed.get("response_body_b64"))
            signature = self._decode(signed.get("signature_b64"))
            envelope = ProviderResponseEnvelope(
                response_body=body, signature=signature,
                key_id=signed.get("key_id"), request_id=signed.get("request_id"),
                nonce=signed.get("nonce"), market_id=signed.get("market_id"),
                provider_id=signed.get("provider_id"),
                issued_at=datetime.fromisoformat(str(signed.get("issued_at")).replace("Z","+00:00")),
                expires_at=datetime.fromisoformat(str(signed.get("expires_at")).replace("Z","+00:00")))
            fields = ("market_id", "release_id", "artifact_digest", "observed_at",
                      "authenticated", "consistency", "revision")
            if any(field not in readback for field in fields):
                return False
            claims = {field: readback[field] for field in fields}
            expected_body = json.dumps(
                claims, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
            if body != expected_body or claims["market_id"] != expected_market_id:
                return False
            request_id, nonce = self.challenge_lookup(expected_market_id, str(envelope.request_id))
            return self.boundary.accept(
                envelope, expected_request_id=request_id, expected_nonce=nonce,
                expected_market_id=expected_market_id,
                expected_provider_id=self.provider_id)
        except (KeyError, TypeError, ValueError, OverflowError):
            return False

"""Fail-closed orchestration boundary for authenticated provider responses.

Cryptographic verification is injected; this module does not implement
signatures. The authenticator must verify a canonical signed representation
that includes every envelope field and response bytes.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Protocol

from .provider_replay_protection import ReplayProtectionStore


@dataclass(frozen=True)
class ProviderResponseEnvelope:
    response_body: bytes
    signature: bytes
    key_id: str
    request_id: str
    nonce: str
    market_id: str
    provider_id: str
    issued_at: datetime
    expires_at: datetime


class ProviderResponseAuthenticator(Protocol):
    """Adapter to an established signature library and managed trust store."""

    def verify(self, envelope: ProviderResponseEnvelope, *, expected_provider_id: str) -> bool:
        """Verify signature, trusted key identity, and canonical signed envelope."""


class ProviderResponseTrustBoundary:
    """Authenticate, bind, then consume a one-time challenge before use."""

    def __init__(
        self, *, authenticator: ProviderResponseAuthenticator | None,
        replay_store: ReplayProtectionStore,
        challenge_consumer: Callable[..., bool] | None = None,
    ) -> None:
        self.authenticator = authenticator
        self.replay_store = replay_store
        self.challenge_consumer = challenge_consumer

    def accept(
        self, envelope: ProviderResponseEnvelope, *, expected_request_id: str,
        expected_nonce: str, expected_market_id: str, expected_provider_id: str,
        now: datetime | None = None,
    ) -> bool:
        """Return true only for authenticated, context-bound, unexpired, unused response."""
        if self.authenticator is None:
            return False
        if not isinstance(envelope, ProviderResponseEnvelope):
            return False
        expected = (expected_request_id, expected_nonce, expected_market_id, expected_provider_id)
        actual = (envelope.request_id, envelope.nonce, envelope.market_id, envelope.provider_id)
        if actual != expected or any(not isinstance(v, str) or not v.strip() for v in actual):
            return False
        if not isinstance(envelope.response_body, bytes) or not envelope.response_body:
            return False
        if not isinstance(envelope.signature, bytes) or not envelope.signature:
            return False
        if not isinstance(envelope.key_id, str) or not envelope.key_id.strip():
            return False
        try:
            verified = self.authenticator.verify(
                envelope, expected_provider_id=expected_provider_id
            )
        except Exception:
            return False
        if verified is not True:
            return False
        try:
            consumer = self.challenge_consumer or self.replay_store.consume
            return consumer(
                request_id=envelope.request_id, nonce=envelope.nonce,
                market_id=envelope.market_id, provider_id=envelope.provider_id,
                issued_at=envelope.issued_at, expires_at=envelope.expires_at, now=now,
            )
        except (TypeError, ValueError):
            return False

"""Controlled request lifecycle joining challenge issuance to managed response trust.

Provider-specific network behavior is injected as a transport callable. This
module never handles credentials, chooses provider URLs, or returns unverified
response bytes to callers.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable

from .provider_challenge_registry import SQLiteProviderChallengeRegistry
from .provider_response_trust import ProviderResponseEnvelope
from .provider_trust_service import ManagedProviderTrustService


@dataclass(frozen=True)
class ProviderRequest:
    """Immutable provider request carrying connector-issued challenge context."""

    request_id: str
    nonce: str
    market_id: str
    provider_id: str
    issued_at: datetime
    expires_at: datetime
    body: bytes


ProviderTransport = Callable[[ProviderRequest], ProviderResponseEnvelope]


class ControlledProviderConnector:
    """Issue, send, authenticate, and consume one provider request challenge."""

    def __init__(
        self,
        *,
        challenge_registry: SQLiteProviderChallengeRegistry,
        trust_service: ManagedProviderTrustService,
        transport: ProviderTransport,
    ) -> None:
        if not isinstance(challenge_registry, SQLiteProviderChallengeRegistry):
            raise TypeError("challenge_registry must be a SQLiteProviderChallengeRegistry")
        if not challenge_registry.is_durable:
            raise ValueError("provider connector requires a durable challenge registry")
        if not isinstance(trust_service, ManagedProviderTrustService):
            raise TypeError("trust_service must be a ManagedProviderTrustService")
        if not callable(transport):
            raise TypeError("transport must be callable")
        self._challenges = challenge_registry
        self._trust = trust_service
        self._transport = transport
        self._closed = False

    def fetch(self, *, market_id: str, provider_id: str, body: bytes) -> bytes | None:
        """Return authenticated response bytes, or None on every failure."""
        if self._closed or not self._trust.audit_healthy():
            return None
        if not isinstance(body, bytes) or not body:
            return None
        try:
            challenge = self._challenges.issue(market_id=market_id, provider_id=provider_id)
            request = ProviderRequest(
                request_id=challenge.request_id,
                nonce=challenge.nonce,
                market_id=challenge.market_id,
                provider_id=challenge.provider_id,
                issued_at=challenge.issued_at,
                expires_at=challenge.expires_at,
                body=body,
            )
            envelope = self._transport(request)
            if not isinstance(envelope, ProviderResponseEnvelope):
                return None
            issued = self._challenges.resolve(
                market_id=market_id,
                request_id=challenge.request_id,
                provider_id=provider_id,
            )
            if (
                envelope.request_id != issued.request_id
                or envelope.nonce != issued.nonce
                or envelope.market_id != issued.market_id
                or envelope.provider_id != issued.provider_id
                or envelope.issued_at != issued.issued_at
                or envelope.expires_at != issued.expires_at
            ):
                return None
            if not self._trust.verify_provider_response(
                envelope,
                expected_request_id=issued.request_id,
                expected_nonce=issued.nonce,
                expected_market_id=issued.market_id,
                expected_provider_id=issued.provider_id,
            ):
                return None
            return envelope.response_body
        except Exception:
            return None

    def close(self) -> None:
        """Stop new requests; stores and services remain owned by their caller."""
        self._closed = True

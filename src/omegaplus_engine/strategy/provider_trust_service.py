"""Provider-facing service boundary backed by managed trust and replay controls."""
from __future__ import annotations

from .provider_challenge_registry import SQLiteProviderChallengeRegistry
from .provider_response_signature import Ed25519ProviderResponseAuthenticator
from .provider_response_trust import ProviderResponseEnvelope, ProviderResponseTrustBoundary
from .provider_replay_protection import ReplayProtectionStore
from .provider_trust_bootstrap import load_managed_provider_trust_runtime
from .provider_trust_runtime import ManagedProviderTrustRuntime


class ManagedProviderTrustService:
    """Application boundary binding signed responses to persisted issued challenges.

    A caller-supplied expected context is not sufficient: the service independently
    resolves that context from its durable challenge registry and checks the exact
    persisted timestamps before signature verification and replay consumption.
    """

    def __init__(
        self, runtime: ManagedProviderTrustRuntime,
        replay_store: ReplayProtectionStore,
        challenge_registry: SQLiteProviderChallengeRegistry,
    ) -> None:
        if not isinstance(runtime, ManagedProviderTrustRuntime):
            raise TypeError("runtime must be a ManagedProviderTrustRuntime")
        if not isinstance(replay_store, ReplayProtectionStore):
            raise TypeError("replay_store must be a ReplayProtectionStore")
        if not isinstance(challenge_registry, SQLiteProviderChallengeRegistry):
            raise TypeError("challenge_registry must be a SQLiteProviderChallengeRegistry")
        if not challenge_registry.is_durable:
            raise ValueError("managed provider trust service requires a durable challenge registry")
        self._runtime = runtime
        self._replay_store = replay_store
        self._challenge_registry = challenge_registry
        self._closed = False

    @classmethod
    def from_config(
        cls, config_path: str, *, replay_database: str, challenge_database: str,
    ) -> "ManagedProviderTrustService":
        """Open managed trust, durable replay storage, and durable challenge storage."""
        for value, name in ((replay_database, "replay_database"),
                            (challenge_database, "challenge_database")):
            if not isinstance(value, str) or not value.strip() or value == ":memory:":
                raise ValueError(f"{name} must be a durable SQLite file path")
        if replay_database == challenge_database:
            raise ValueError("replay and challenge databases must be distinct")
        return cls(
            load_managed_provider_trust_runtime(config_path),
            ReplayProtectionStore(replay_database),
            SQLiteProviderChallengeRegistry(challenge_database),
        )

    def uses_challenge_registry(self, registry: SQLiteProviderChallengeRegistry) -> bool:
        """Allow connectors to prove they share the service's issued-challenge source."""
        return not self._closed and self._challenge_registry is registry

    def apply_signed_trust_update(self, signed_bundle: bytes) -> None:
        """Apply an update only when signed by the pinned managed signing-root store."""
        self._ensure_open_and_healthy()
        self._runtime.apply_signed_update(signed_bundle)
        self._ensure_open_and_healthy()

    def verify_provider_response(
        self, envelope: ProviderResponseEnvelope, *,
        expected_request_id: str, expected_nonce: str,
        expected_market_id: str, expected_provider_id: str,
    ) -> bool:
        """Verify only against exact persisted challenge context; consume it once."""
        try:
            self._ensure_open_and_healthy()
            challenge = self._challenge_registry.resolve(
                market_id=expected_market_id,
                request_id=expected_request_id,
                provider_id=expected_provider_id,
            )
            if (
                not isinstance(envelope, ProviderResponseEnvelope)
                or envelope.request_id != challenge.request_id
                or envelope.nonce != challenge.nonce
                or envelope.market_id != challenge.market_id
                or envelope.provider_id != challenge.provider_id
                or envelope.issued_at != challenge.issued_at
                or envelope.expires_at != challenge.expires_at
                or expected_nonce != challenge.nonce
            ):
                return False
            snapshot = self._runtime.provider_snapshot()
            authenticator = Ed25519ProviderResponseAuthenticator(snapshot.keys)
            boundary = ProviderResponseTrustBoundary(
                authenticator=authenticator, replay_store=self._replay_store,
                challenge_consumer=self._challenge_registry.consume,
            )
            accepted = boundary.accept(
                envelope,
                expected_request_id=challenge.request_id,
                expected_nonce=challenge.nonce,
                expected_market_id=challenge.market_id,
                expected_provider_id=challenge.provider_id,
            )
            self._ensure_open_and_healthy()
            return accepted
        except Exception:
            return False

    def audit_healthy(self) -> bool:
        if self._closed:
            return False
        try:
            return self._runtime.audit_healthy()
        except Exception:
            return False

    def _ensure_open_and_healthy(self) -> None:
        if self._closed:
            raise RuntimeError("provider trust service is closed")
        if not self._runtime.audit_healthy():
            raise RuntimeError("managed provider trust audit is unhealthy")

    def close(self) -> None:
        if not self._closed:
            try:
                self._replay_store.close()
            finally:
                try:
                    self._challenge_registry.close()
                finally:
                    self._runtime.close()
                    self._closed = True

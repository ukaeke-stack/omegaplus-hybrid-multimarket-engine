"""Provider-facing service boundary backed by managed trust and replay controls."""
from __future__ import annotations

from .provider_response_signature import Ed25519ProviderResponseAuthenticator
from .provider_response_trust import ProviderResponseEnvelope, ProviderResponseTrustBoundary
from .provider_replay_protection import ReplayProtectionStore
from .provider_trust_bootstrap import load_managed_provider_trust_runtime
from .provider_trust_runtime import ManagedProviderTrustRuntime


class ManagedProviderTrustService:
    """Application boundary for signed provider responses and trust updates.

    Callers must supply the request context they issued. Signature verification
    is followed by durable one-time challenge consumption; raw signature checks
    alone are never exposed as an acceptance decision.
    """

    def __init__(
        self, runtime: ManagedProviderTrustRuntime,
        replay_store: ReplayProtectionStore,
    ) -> None:
        if not isinstance(runtime, ManagedProviderTrustRuntime):
            raise TypeError("runtime must be a ManagedProviderTrustRuntime")
        if not isinstance(replay_store, ReplayProtectionStore):
            raise TypeError("replay_store must be a ReplayProtectionStore")
        self._runtime = runtime
        self._replay_store = replay_store
        self._closed = False

    @classmethod
    def from_config(
        cls, config_path: str, *, replay_database: str,
    ) -> "ManagedProviderTrustService":
        """Open managed trust and a separately provisioned durable replay store."""
        if not isinstance(replay_database, str) or not replay_database.strip() or replay_database == ":memory:":
            raise ValueError("replay_database must be a durable SQLite file path")
        return cls(
            load_managed_provider_trust_runtime(config_path),
            ReplayProtectionStore(replay_database),
        )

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
        """Authenticate exact request context and atomically consume it once."""
        try:
            self._ensure_open_and_healthy()
            snapshot = self._runtime.provider_snapshot()
            authenticator = Ed25519ProviderResponseAuthenticator(snapshot.keys)
            boundary = ProviderResponseTrustBoundary(
                authenticator=authenticator, replay_store=self._replay_store,
            )
            accepted = boundary.accept(
                envelope,
                expected_request_id=expected_request_id,
                expected_nonce=expected_nonce,
                expected_market_id=expected_market_id,
                expected_provider_id=expected_provider_id,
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
                self._runtime.close()
                self._closed = True

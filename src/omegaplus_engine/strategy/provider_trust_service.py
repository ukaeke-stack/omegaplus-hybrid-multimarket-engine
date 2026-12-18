"""Provider-facing service boundary backed by the managed trust runtime."""
from __future__ import annotations

from .provider_response_signature import Ed25519ProviderResponseAuthenticator
from .provider_response_trust import ProviderResponseEnvelope
from .provider_trust_bootstrap import load_managed_provider_trust_runtime
from .provider_trust_runtime import ManagedProviderTrustRuntime


class ManagedProviderTrustService:
    """Single application boundary for provider response verification and trust updates.

    The service reloads the current persisted provider snapshot for every
    verification. It fails closed if the runtime audit is unhealthy and never
    accepts caller-supplied key maps or trust snapshots.
    """

    def __init__(self, runtime: ManagedProviderTrustRuntime) -> None:
        if not isinstance(runtime, ManagedProviderTrustRuntime):
            raise TypeError("runtime must be a ManagedProviderTrustRuntime")
        self._runtime = runtime
        self._closed = False

    @classmethod
    def from_config(cls, config_path: str) -> "ManagedProviderTrustService":
        """Open the managed runtime from the explicit protected deployment config."""
        return cls(load_managed_provider_trust_runtime(config_path))

    def apply_signed_trust_update(self, signed_bundle: bytes) -> None:
        """Apply an update only when signed by the pinned managed signing-root store."""
        self._ensure_open_and_healthy()
        self._runtime.apply_signed_update(signed_bundle)
        self._ensure_open_and_healthy()

    def verify_provider_response(
        self, envelope: ProviderResponseEnvelope, *, expected_provider_id: str
    ) -> bool:
        """Verify against the latest durable trust snapshot; false on any trust failure."""
        try:
            self._ensure_open_and_healthy()
            snapshot = self._runtime.provider_snapshot()
            verifier = Ed25519ProviderResponseAuthenticator(snapshot.keys)
            accepted = verifier.verify(
                envelope, expected_provider_id=expected_provider_id
            )
            # Detect concurrent trust/audit failure before returning an acceptance.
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
            self._runtime.close()
            self._closed = True

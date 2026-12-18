from __future__ import annotations

from .provider_response_signature import Ed25519ProviderResponseAuthenticator, ProviderResponseEnvelope
from .provider_trust_store import ProviderTrustStoreManager


class ManagedProviderResponseAuthenticator:
    """Resolve the current atomic trust snapshot for every verification attempt."""

    def __init__(self, manager: ProviderTrustStoreManager) -> None:
        if not isinstance(manager, ProviderTrustStoreManager):
            raise TypeError("manager must be a ProviderTrustStoreManager")
        self._manager = manager

    def verify(self, envelope: ProviderResponseEnvelope, *, expected_provider_id: str) -> bool:
        snapshot = self._manager.snapshot()
        try:
            verifier = Ed25519ProviderResponseAuthenticator(snapshot.keys)
            return verifier.verify(envelope, expected_provider_id=expected_provider_id)
        except (TypeError, ValueError):
            return False

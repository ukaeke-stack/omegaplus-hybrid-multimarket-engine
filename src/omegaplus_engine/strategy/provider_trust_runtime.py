"""Production-facing managed provider-trust update runtime.

Bootstrap snapshots and database locations must be provisioned by the deployment
operator from protected configuration. This module deliberately accepts no
caller-supplied signing-key map and exposes only managed signed updates.
"""
from __future__ import annotations

from pathlib import Path

from .provider_signing_roots import ProviderSigningRootManager, SigningRootSnapshot
from .provider_trust_store import ProviderTrustStoreManager, ProviderTrustStoreSnapshot


class ManagedProviderTrustRuntime:
    """Own both durable trust managers and enforce pinned identities at runtime."""

    def __init__(
        self,
        *,
        provider_bootstrap: ProviderTrustStoreSnapshot,
        signing_root_bootstrap: SigningRootSnapshot,
        provider_database: str,
        signing_root_database: str,
        expected_provider_store_id: str,
        expected_signing_root_store_id: str,
    ) -> None:
        self._validate_database_path(provider_database, "provider_database")
        self._validate_database_path(signing_root_database, "signing_root_database")
        if Path(provider_database).resolve() == Path(signing_root_database).resolve():
            raise ValueError("provider and signing-root stores require separate database files")
        if not isinstance(expected_provider_store_id, str) or not expected_provider_store_id.strip():
            raise ValueError("expected_provider_store_id is required")
        if not isinstance(expected_signing_root_store_id, str) or not expected_signing_root_store_id.strip():
            raise ValueError("expected_signing_root_store_id is required")
        if provider_bootstrap.store_id != expected_provider_store_id:
            raise ValueError("provider bootstrap identity does not match pinned configuration")
        if signing_root_bootstrap.store_id != expected_signing_root_store_id:
            raise ValueError("signing-root bootstrap identity does not match pinned configuration")

        self._expected_provider_store_id = expected_provider_store_id
        self._expected_signing_root_store_id = expected_signing_root_store_id
        self._closed = False
        self._roots = ProviderSigningRootManager(
            signing_root_bootstrap, database=signing_root_database
        )
        try:
            self._trust = ProviderTrustStoreManager(
                provider_bootstrap, database=provider_database
            )
            if self._trust.snapshot().store_id != self._expected_provider_store_id:
                raise ValueError("persisted provider trust identity mismatch")
            if self._roots.snapshot().store_id != self._expected_signing_root_store_id:
                raise ValueError("persisted signing-root identity mismatch")
            if not self._trust.audit_chain_valid() or not self._roots.audit_chain_valid():
                raise RuntimeError("provider trust audit integrity check failed")
        except Exception:
            self._roots.close()
            trust = getattr(self, "_trust", None)
            if trust is not None:
                trust.close()
            raise

    @staticmethod
    def _validate_database_path(value: str, field: str) -> None:
        if not isinstance(value, str) or not value.strip() or value == ":memory:":
            raise ValueError(f"{field} must be a durable SQLite file path")

    def apply_signed_update(self, raw: bytes) -> None:
        """Apply only an Ed25519 update authenticated by the pinned managed root store."""
        if self._closed:
            raise RuntimeError("provider trust runtime is closed")
        self._trust.replace_signed_managed(
            raw,
            signing_root_manager=self._roots,
            expected_store_id=self._expected_provider_store_id,
            expected_signing_root_store_id=self._expected_signing_root_store_id,
        )

    def provider_snapshot(self) -> ProviderTrustStoreSnapshot:
        if self._closed:
            raise RuntimeError("provider trust runtime is closed")
        return self._trust.snapshot()

    def signing_root_snapshot(self) -> SigningRootSnapshot:
        if self._closed:
            raise RuntimeError("provider trust runtime is closed")
        return self._roots.snapshot()

    def audit_healthy(self) -> bool:
        if self._closed:
            raise RuntimeError("provider trust runtime is closed")
        return self._trust.audit_chain_valid() and self._roots.audit_chain_valid()

    def close(self) -> None:
        if not self._closed:
            self._trust.close()
            self._roots.close()
            self._closed = True

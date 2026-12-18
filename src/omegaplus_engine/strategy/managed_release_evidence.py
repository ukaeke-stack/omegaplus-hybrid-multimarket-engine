"""Purpose-scoped resolver for managed release-evidence signing keys.

The supplied root manager must be dedicated to release-evidence signers and
bootstrapped from a separately pinned trust-store identity. This adapter does
not accept raw key maps or private key material.
"""
from __future__ import annotations

from datetime import datetime

from .provider_signing_roots import ProviderSigningRootManager
from .release_evidence import verify_signed_release_evidence

RELEASE_EVIDENCE_PURPOSE = "release_evidence"


class ManagedReleaseEvidenceVerifier:
    """Verify release evidence using a dedicated managed signing-root store."""

    def __init__(
        self,
        *,
        signing_roots: ProviderSigningRootManager,
        expected_store_id: str,
    ) -> None:
        if not isinstance(signing_roots, ProviderSigningRootManager):
            raise TypeError("managed signing-root manager is required")
        if not isinstance(expected_store_id, str) or not expected_store_id.strip():
            raise ValueError("expected_store_id is required")
        snapshot = signing_roots.snapshot()
        if snapshot.store_id != expected_store_id:
            raise ValueError("release-evidence signing-root store identity mismatch")
        self._roots = signing_roots
        self._store_id = expected_store_id

    def verify(
        self,
        envelope_bytes: bytes,
        *,
        expected_market_id: str,
        expected_artifact_digest: str,
        now: datetime | None = None,
        max_age_seconds: int = 900,
        purpose: str = RELEASE_EVIDENCE_PURPOSE,
    ):
        if purpose != RELEASE_EVIDENCE_PURPOSE:
            raise ValueError("signing key purpose mismatch")
        # Keep root state stable for the entire signature verification. This
        # prevents a concurrent revocation from racing an in-flight decision.
        with self._roots.verification_lease():
            snapshot = self._roots.snapshot()
            if snapshot.store_id != self._store_id:
                raise ValueError("release-evidence signing-root store identity changed")
            import json
            try:
                envelope = json.loads(envelope_bytes)
                key_id = envelope["key_id"]
            except (TypeError, ValueError, KeyError) as exc:
                raise ValueError("invalid release evidence envelope") from exc
            public_key = self._roots.resolve(key_id, now=now)
            return verify_signed_release_evidence(
                envelope_bytes,
                trusted_public_keys={key_id: public_key},
                expected_market_id=expected_market_id,
                expected_artifact_digest=expected_artifact_digest,
                now=now,
                max_age_seconds=max_age_seconds,
            )

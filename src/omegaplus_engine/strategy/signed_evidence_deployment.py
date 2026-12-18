"""Signed-evidence-only facade for controlled deployment decisions.

Callers submit an evidence envelope, never a preconstructed ReleaseEvidence
object. ManagedReleaseEvidenceVerifier authenticates the envelope and resolves
its signing key from the pinned, revocable trust-root store before the existing
quality gate or artifact registry is consulted.
"""
from __future__ import annotations

from datetime import datetime

from collections.abc import Callable
from typing import Protocol

from .managed_release_evidence import ManagedReleaseEvidenceVerifier


class _DeploymentAdapter(Protocol):
    def deploy(self, **kwargs) -> dict[str, object]: ...


class _EvidenceVerifier(Protocol):
    def verify(self, envelope_bytes: bytes, **kwargs): ...


class SignedEvidenceDeploymentGate:
    """Expose deployment through managed signed evidence, not caller assertions."""

    def __init__(
        self,
        *,
        adapter: _DeploymentAdapter,
        evidence_verifier: _EvidenceVerifier,
        max_evidence_age_seconds: int = 900,
    ) -> None:
        if not callable(getattr(adapter, "deploy", None)):
            raise TypeError("deployment adapter must provide deploy()")
        if not callable(getattr(evidence_verifier, "verify", None)):
            raise TypeError("evidence verifier must provide verify()")
        if (isinstance(max_evidence_age_seconds, bool)
                or not isinstance(max_evidence_age_seconds, int)
                or max_evidence_age_seconds <= 0):
            raise ValueError("max_evidence_age_seconds must be a positive integer")
        self.__adapter = adapter
        self.__verifier = evidence_verifier
        self.__max_age = max_evidence_age_seconds

    def deploy(
        self,
        *,
        signed_evidence: bytes,
        market_id: str,
        artifact_digest: str,
        release_id: str,
        expected_current_release_id: str | None,
        expected_current_digest: str | None = None,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, object]:
        """Verify signer, freshness and exact binding before evaluating release gates."""
        try:
            evidence = self.__verifier.verify(
                signed_evidence,
                expected_market_id=market_id,
                expected_artifact_digest=artifact_digest,
                now=now,
                max_age_seconds=self.__max_age,
            )
        except (TypeError, ValueError) as exc:
            return {
                "decision": "blocked",
                "reason": "signed_release_evidence_rejected",
                "detail": str(exc),
            }
        return self.__adapter.deploy(
            policy_evidence=evidence,
            release_id=release_id,
            expected_current_release_id=expected_current_release_id,
            expected_current_digest=expected_current_digest,
            idempotency_key=idempotency_key,
            now=now,
        )

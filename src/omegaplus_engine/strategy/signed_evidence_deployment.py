"""Signed-evidence and independently authorized deployment facade.

Quality evidence and deployment authorization are separate signed statements,
verified against purpose-separated managed trust stores before deployment.
"""
from __future__ import annotations

from datetime import datetime
from typing import Protocol


class _DeploymentAdapter(Protocol):
    def _deploy_verified_evidence(self, **kwargs) -> dict[str, object]: ...


class _EvidenceVerifier(Protocol):
    def verify(self, envelope_bytes: bytes, **kwargs): ...


class _AuthorizationVerifier(Protocol):
    def verify_and_consume(self, envelope_bytes: bytes, **kwargs) -> dict[str, str]: ...


class SignedEvidenceDeploymentGate:
    """Require both signed quality evidence and one-time scoped authorization."""

    def __init__(
        self,
        *,
        adapter: _DeploymentAdapter,
        evidence_verifier: _EvidenceVerifier,
        deployment_authorization_verifier: _AuthorizationVerifier | None = None,
        max_evidence_age_seconds: int = 900,
    ) -> None:
        if not callable(getattr(adapter, "_deploy_verified_evidence", None)):
            raise TypeError("deployment core must provide internal verified-evidence execution")
        if not callable(getattr(evidence_verifier, "verify", None)):
            raise TypeError("evidence verifier must provide verify()")
        if (deployment_authorization_verifier is not None
                and not callable(getattr(deployment_authorization_verifier, "verify_and_consume", None))):
            raise TypeError("deployment authorization verifier must provide verify_and_consume()")
        if (isinstance(max_evidence_age_seconds, bool)
                or not isinstance(max_evidence_age_seconds, int)
                or max_evidence_age_seconds <= 0):
            raise ValueError("max_evidence_age_seconds must be a positive integer")
        self.__adapter = adapter
        self.__verifier = evidence_verifier
        self.__authorization_verifier = deployment_authorization_verifier
        self.__max_age = max_evidence_age_seconds

    def deploy(
        self,
        *,
        signed_evidence: bytes,
        deployment_authorization: bytes | None = None,
        market_id: str,
        artifact_digest: str,
        release_id: str,
        expected_current_release_id: str | None,
        expected_current_digest: str | None = None,
        idempotency_key: str,
        now: datetime | None = None,
    ) -> dict[str, object]:
        """Verify both independently rooted statements before invoking deployment core."""
        if self.__authorization_verifier is None or not isinstance(deployment_authorization, bytes):
            return {"decision": "blocked", "reason": "deployment_authorization_missing_or_unconfigured"}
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
        try:
            authorization = self.__authorization_verifier.verify_and_consume(
                deployment_authorization,
                expected_market_id=market_id,
                expected_artifact_digest=artifact_digest,
                expected_release_id=release_id,
                now=now,
            )
        except (TypeError, ValueError) as exc:
            return {
                "decision": "blocked",
                "reason": "deployment_authorization_rejected",
                "detail": str(exc),
            }
        return self.__adapter._deploy_verified_evidence(
            policy_evidence=evidence,
            release_id=release_id,
            expected_current_release_id=expected_current_release_id,
            expected_current_digest=expected_current_digest,
            idempotency_key=idempotency_key,
            now=now,
            authorization_id=authorization["authorization_id"],
        )

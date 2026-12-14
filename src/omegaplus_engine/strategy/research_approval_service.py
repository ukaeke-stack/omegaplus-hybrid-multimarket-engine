"""Trusted service boundary for research approval lifecycle writes.

Authentication is deliberately delegated to an injected application adapter.
The registry remains a persistence component and must not be exposed directly
to untrusted request handlers.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, Generic, TypeVar

from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry

Credential = TypeVar("Credential")
PrincipalResolver = Callable[[Credential], "AuthenticatedResearchPrincipal | None"]

REVIEW_PERMISSION = "research_approval:review"
REVOKE_PERMISSION = "research_approval:revoke"


@dataclass(frozen=True, slots=True)
class AuthenticatedResearchPrincipal:
    """Identity and permissions asserted by a trusted authentication adapter."""

    subject_id: str
    permissions: frozenset[str]


class ResearchApprovalService(Generic[Credential]):
    """Authorize lifecycle writes using a trusted principal resolver.

    The resolver must validate the supplied credential against the application's
    real identity provider/session and return None for invalid or expired
    credentials. Never build the resolver from request-body actor strings.
    """

    def __init__(
        self,
        registry: ResearchHypothesisRegistry,
        resolve_principal: PrincipalResolver,
    ) -> None:
        if not isinstance(registry, ResearchHypothesisRegistry):
            raise ValueError("registry must be a ResearchHypothesisRegistry")
        if not callable(resolve_principal):
            raise ValueError("resolve_principal must be callable")
        self._registry = registry
        self._resolve_principal = resolve_principal

    def approve_or_reject(
        self,
        credential: Credential,
        hypothesis_id: str,
        decision: str,
        *,
        note: str,
        occurred_at_utc: datetime | None = None,
        expires_at_utc: datetime | None = None,
    ) -> str:
        principal = self._authorize(credential, REVIEW_PERMISSION)
        return self._registry.record_review(
            hypothesis_id,
            decision,
            actor=principal.subject_id,
            note=note,
            occurred_at_utc=occurred_at_utc,
            expires_at_utc=expires_at_utc,
        )

    def revoke(
        self,
        credential: Credential,
        hypothesis_id: str,
        *,
        note: str,
        occurred_at_utc: datetime | None = None,
    ) -> str:
        principal = self._authorize(credential, REVOKE_PERMISSION)
        return self._registry.revoke_approval(
            hypothesis_id,
            actor=principal.subject_id,
            note=note,
            occurred_at_utc=occurred_at_utc,
        )

    def _authorize(
        self, credential: Credential, required_permission: str
    ) -> AuthenticatedResearchPrincipal:
        principal = self._resolve_principal(credential)
        if not isinstance(principal, AuthenticatedResearchPrincipal):
            raise PermissionError("valid authenticated research principal required")
        if not isinstance(principal.subject_id, str) or not principal.subject_id.strip():
            raise PermissionError("authenticated principal has no stable subject identifier")
        if principal.subject_id.strip().casefold() == "system":
            raise PermissionError("system identity cannot perform human approval actions")
        if (not isinstance(principal.permissions, frozenset)
                or any(not isinstance(item, str) or not item.strip()
                       for item in principal.permissions)):
            raise PermissionError("authenticated principal permissions are malformed")
        if required_permission not in principal.permissions:
            raise PermissionError(f"missing required permission: {required_permission}")
        return AuthenticatedResearchPrincipal(
            subject_id=principal.subject_id.strip(),
            permissions=principal.permissions,
        )

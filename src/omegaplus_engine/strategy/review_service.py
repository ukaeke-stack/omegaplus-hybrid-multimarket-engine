"""Authenticated service boundary for hypothesis review and revocation.

The registry intentionally accepts actor labels, not credentials. This module
keeps credentials outside the registry and derives the audit actor exclusively
from a principal returned by a trusted authentication adapter.

This is an integration boundary, not an identity provider. Production callers
must inject an authenticator backed by the application's verified identity
system; never implement it by trusting a username supplied by the caller.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Callable, FrozenSet

from omegaplus_engine.strategy.hypothesis_registry import ResearchHypothesisRegistry


REVIEW_PERMISSION = "hypotheses:review"
REVOKE_PERMISSION = "hypotheses:revoke"


@dataclass(frozen=True, slots=True)
class AuthenticatedReviewer:
    """Identity assertion returned by the trusted authentication adapter."""

    subject: str
    permissions: FrozenSet[str]

    def __post_init__(self) -> None:
        if not isinstance(self.subject, str) or not self.subject.strip():
            raise ValueError("authenticated reviewer subject must be non-empty")
        if not isinstance(self.permissions, frozenset) or any(
            not isinstance(permission, str) or not permission.strip()
            for permission in self.permissions
        ):
            raise ValueError("authenticated reviewer permissions must be an immutable frozenset")


Authenticator = Callable[[str], AuthenticatedReviewer]


class ReviewerAuthenticationError(PermissionError):
    """Credential could not be mapped to a verified reviewer principal."""


class ReviewerAuthorizationError(PermissionError):
    """Verified principal lacks permission for the requested review action."""


class HypothesisReviewService:
    """Expose registry review operations only through verified principals.

    The authenticator is the trust anchor. It must validate credentials,
    signature/issuer/audience/expiry as appropriate, and return the stable
    authenticated subject plus effective permissions. This service never
    accepts an actor label from the request.
    """

    def __init__(
        self,
        registry: ResearchHypothesisRegistry,
        authenticate: Authenticator,
    ) -> None:
        if not isinstance(registry, ResearchHypothesisRegistry):
            raise ValueError("registry must be a ResearchHypothesisRegistry")
        if not callable(authenticate):
            raise ValueError("authenticate must be a trusted callable")
        self._registry = registry
        self._authenticate = authenticate

    def _principal(self, credential: str, permission: str) -> AuthenticatedReviewer:
        if not isinstance(credential, str) or not credential.strip():
            raise ReviewerAuthenticationError("review credential must be non-empty")
        try:
            principal = self._authenticate(credential)
        except Exception as exc:
            raise ReviewerAuthenticationError("review credential was not authenticated") from exc
        if not isinstance(principal, AuthenticatedReviewer):
            raise ReviewerAuthenticationError("authenticator returned no verified reviewer principal")
        if not isinstance(principal.subject, str) or not principal.subject.strip():
            raise ReviewerAuthenticationError("authenticated reviewer subject must be non-empty")
        if not isinstance(principal.permissions, frozenset):
            raise ReviewerAuthenticationError("authenticated reviewer permissions must be immutable")
        if permission not in principal.permissions:
            raise ReviewerAuthorizationError(f"reviewer lacks required permission: {permission}")
        return principal

    def record_review(
        self,
        credential: str,
        hypothesis_id: str,
        decision: str,
        *,
        note: str,
        occurred_at_utc: datetime | None = None,
    ) -> str:
        """Record a decision with actor derived from the verified principal."""
        principal = self._principal(credential, REVIEW_PERMISSION)
        return self._registry.record_review(
            hypothesis_id,
            decision,
            actor=principal.subject.strip(),
            note=note,
            occurred_at_utc=occurred_at_utc,
        )

    def revoke_approval(
        self,
        credential: str,
        hypothesis_id: str,
        *,
        note: str,
        occurred_at_utc: datetime | None = None,
    ) -> str:
        """Revoke approval with actor derived from the verified principal."""
        principal = self._principal(credential, REVOKE_PERMISSION)
        return self._registry.revoke_approval(
            hypothesis_id,
            actor=principal.subject.strip(),
            note=note,
            occurred_at_utc=occurred_at_utc,
        )

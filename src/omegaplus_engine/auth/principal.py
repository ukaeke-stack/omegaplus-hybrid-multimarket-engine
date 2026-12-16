"""Verified access-token claims and account-scoped read authorization.

Cryptographic token verification is delegated to a configured provider adapter.
The injected verifier MUST validate signature, allowed algorithm, issuer,
audience and token type against trusted runtime configuration.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
import time
from typing import Callable, Mapping, Protocol, Sequence

class AccessTokenVerifier(Protocol):
    """Return claims only after cryptographic verification of the raw token."""
    def verify(self, token: str) -> Mapping[str, object]: ...

@dataclass(frozen=True)
class AccountMembership:
    account_id: str
    roles: tuple[str, ...]

@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Immutable normalized identity created by the authenticator service."""
    subject: str
    issuer: str
    audience: str
    expires_at: float
    memberships: tuple[AccountMembership, ...]

    def roles_for(self, account_id: str) -> frozenset[str]:
        for membership in self.memberships:
            if membership.account_id == account_id:
                return frozenset(membership.roles)
        return frozenset()

class AccessTokenAuthenticator:
    """Normalize claims returned by a trusted cryptographic verifier."""
    def __init__(self, *, verifier: AccessTokenVerifier, issuer: str,
                 audience: str, clock: Callable[[], float]) -> None:
        if not issuer.strip() or not audience.strip():
            raise ValueError("trusted issuer and audience are required")
        self._verifier, self._issuer = verifier, issuer
        self._audience, self._clock = audience, clock

    def authenticate(self, token: str) -> AuthenticatedPrincipal:
        if not isinstance(token, str) or not token.strip():
            raise PermissionError("missing bearer token")
        try:
            claims = self._verifier.verify(token)
        except Exception as exc:
            raise PermissionError("invalid access token") from exc
        if not isinstance(claims, Mapping):
            raise PermissionError("invalid access token claims")
        issuer, subject = claims.get("iss"), claims.get("sub")
        aud_claim, expires, not_before = claims.get("aud"), claims.get("exp"), claims.get("nbf", 0)
        now = self._clock()
        audiences = (aud_claim,) if isinstance(aud_claim, str) else aud_claim
        if issuer != self._issuer or not isinstance(subject, str) or not subject.strip():
            raise PermissionError("invalid access token identity")
        if not isinstance(audiences, Sequence) or isinstance(audiences, (bytes, bytearray)) or self._audience not in audiences:
            raise PermissionError("invalid access token audience")
        if isinstance(expires, bool) or not isinstance(expires, (int, float)) or not math.isfinite(expires) or expires <= now:
            raise PermissionError("access token expired or missing expiry")
        if isinstance(not_before, bool) or not isinstance(not_before, (int, float)) or not math.isfinite(not_before) or not_before > now:
            raise PermissionError("access token is not yet valid")
        raw_memberships = claims.get("account_memberships", [])
        if not isinstance(raw_memberships, list):
            raise PermissionError("invalid account membership claims")
        memberships, seen = [], set()
        for item in raw_memberships:
            if not isinstance(item, Mapping):
                raise PermissionError("invalid account membership entry")
            account_id, roles = item.get("account_id"), item.get("roles")
            if (not isinstance(account_id, str) or not account_id.strip()
                    or account_id in seen or not isinstance(roles, list) or not roles
                    or any(not isinstance(role, str) or not role.strip() for role in roles)):
                raise PermissionError("invalid account membership entry")
            seen.add(account_id)
            memberships.append(AccountMembership(account_id, tuple(sorted(set(roles)))))
        return AuthenticatedPrincipal(
            subject=subject.strip(), issuer=self._issuer, audience=self._audience,
            expires_at=float(expires), memberships=tuple(memberships),
        )

class PrincipalDirectory(Protocol):
    """Trusted server-side lookup; never populate it from request JSON."""
    def get(self, principal_id: str) -> AuthenticatedPrincipal | None: ...

class AccountReadAuthorizer:
    """Default-deny authorizer for Prediction Centre read resources."""
    _REQUIRED_ROLES = {
        "forecast_history": frozenset({"owner", "admin", "analyst", "viewer"}),
        "verified_performance": frozenset({"owner", "admin", "analyst", "viewer"}),
    }
    def __init__(self, *, directory: PrincipalDirectory, clock: Callable[[], float] = time.time) -> None:
        self._directory = directory
        self._clock = clock

    def can_read(self, *, principal_id: str, account_id: str, resource: str,
                 market_id: str, candidate_id: str) -> bool:
        roles = self._REQUIRED_ROLES.get(resource)
        if roles is None or not market_id.strip() or not candidate_id.strip():
            return False
        principal = self._directory.get(principal_id)
        return bool(principal and principal.expires_at > self._clock() and principal.roles_for(account_id) & roles)

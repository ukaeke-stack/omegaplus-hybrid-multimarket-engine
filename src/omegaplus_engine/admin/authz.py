"""Fail-closed, in-process authorization policy primitives for admin APIs.

This module is not an authentication system or an HTTP middleware. A production
service must construct Principal only from a verified server-side identity and
must persist role assignments and audit decisions outside this module.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class Role(StrEnum):
    SUPER_ADMIN = "super_admin"
    OPERATIONS_ADMIN = "operations_admin"
    DATA_ADMIN = "data_admin"
    MODEL_ADMIN = "model_admin"
    SUPPORT_ADMIN = "support_admin"
    BILLING_ADMIN = "billing_admin"
    AUDITOR = "auditor"


class Permission(StrEnum):
    AUDIT_READ = "audit.read"
    USERS_READ = "users.read"
    USERS_SUSPEND = "users.suspend"
    USERS_REINSTATE = "users.reinstate"
    ROLES_READ = "roles.read"
    ROLES_ASSIGN = "roles.assign"
    PROVIDERS_READ = "providers.read"
    PROVIDERS_CONFIGURE = "providers.configure"
    COLLECTORS_READ = "collectors.read"
    COLLECTORS_PAUSE = "collectors.pause"
    COLLECTORS_RESUME = "collectors.resume"
    MODELS_READ = "models.read"
    MODELS_TRAIN = "models.train"
    MODELS_RELEASE_REQUEST = "models.release.request"
    MODELS_RELEASE_APPROVE = "models.release.approve"
    MARKETS_READ = "markets.read"
    MARKETS_CONFIGURE = "markets.configure"
    BILLING_READ = "billing.read"
    BILLING_REFUND = "billing.refund"
    CONFIG_READ = "config.read"
    CONFIG_WRITE = "config.write"
    OPERATIONS_READ = "operations.read"
    OPERATIONS_RECOVER = "operations.recover"


_ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.SUPER_ADMIN: frozenset(Permission),
    Role.OPERATIONS_ADMIN: frozenset({
        Permission.OPERATIONS_READ, Permission.OPERATIONS_RECOVER,
        Permission.COLLECTORS_READ, Permission.COLLECTORS_PAUSE,
        Permission.COLLECTORS_RESUME, Permission.AUDIT_READ,
    }),
    Role.DATA_ADMIN: frozenset({
        Permission.PROVIDERS_READ, Permission.PROVIDERS_CONFIGURE,
        Permission.COLLECTORS_READ, Permission.AUDIT_READ,
    }),
    Role.MODEL_ADMIN: frozenset({
        Permission.MODELS_READ, Permission.MODELS_TRAIN,
        Permission.MODELS_RELEASE_REQUEST, Permission.AUDIT_READ,
    }),
    Role.SUPPORT_ADMIN: frozenset({
        Permission.USERS_READ, Permission.USERS_SUSPEND,
        Permission.USERS_REINSTATE, Permission.AUDIT_READ,
    }),
    Role.BILLING_ADMIN: frozenset({
        Permission.BILLING_READ, Permission.BILLING_REFUND, Permission.AUDIT_READ,
    }),
    Role.AUDITOR: frozenset({
        Permission.AUDIT_READ, Permission.USERS_READ, Permission.PROVIDERS_READ,
        Permission.COLLECTORS_READ, Permission.MODELS_READ, Permission.MARKETS_READ,
        Permission.BILLING_READ, Permission.CONFIG_READ, Permission.OPERATIONS_READ,
    }),
}

_STEP_UP_REQUIRED = frozenset({
    Permission.ROLES_ASSIGN, Permission.USERS_SUSPEND, Permission.USERS_REINSTATE,
    Permission.PROVIDERS_CONFIGURE, Permission.COLLECTORS_RESUME,
    Permission.MODELS_RELEASE_APPROVE, Permission.MARKETS_CONFIGURE,
    Permission.BILLING_REFUND, Permission.CONFIG_WRITE, Permission.OPERATIONS_RECOVER,
})


@dataclass(frozen=True, slots=True)
class Principal:
    """Server-verified identity and authorization claims for one request."""

    subject_id: str
    roles: frozenset[Role]
    account_scopes: frozenset[str]
    active: bool = True
    mfa_verified: bool = False


def allowed(
    principal: Principal | None,
    permission: Permission | str,
    *,
    account_id: str,
) -> bool:
    """Return whether a principal may perform an action in an account scope.

    Unknown permissions, missing identities, inactive users, empty account IDs,
    missing scope, and privileged actions without step-up MFA are denied.
    """
    if not isinstance(principal, Principal):
        return False
    if (
        not isinstance(principal.subject_id, str)
        or not principal.subject_id.strip()
        or not isinstance(principal.active, bool)
        or not principal.active
        or not isinstance(principal.mfa_verified, bool)
    ):
        return False
    if not isinstance(principal.roles, frozenset) or not isinstance(principal.account_scopes, frozenset):
        return False
    if any(not isinstance(scope, str) or not scope.strip() for scope in principal.account_scopes):
        return False
    if not isinstance(account_id, str) or not account_id.strip():
        return False
    try:
        requested = Permission(permission)
    except (TypeError, ValueError):
        return False

    if not principal.roles or any(not isinstance(role, Role) or role not in _ROLE_PERMISSIONS for role in principal.roles):
        return False
    granted = set().union(*(_ROLE_PERMISSIONS[role] for role in principal.roles))
    if requested not in granted:
        return False
    if "*" not in principal.account_scopes and account_id not in principal.account_scopes:
        return False
    if requested in _STEP_UP_REQUIRED and not principal.mfa_verified:
        return False
    return True


__all__ = ["Permission", "Principal", "Role", "allowed"]

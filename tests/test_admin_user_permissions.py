import pytest

from omegaplus_engine.admin.authz import Permission, Principal, Role, allowed


def principal(role, *, mfa=True, account="acct-1"):
    return Principal(
        subject_id="admin-1",
        roles=frozenset({role}),
        account_scopes=frozenset({account}),
        active=True,
        mfa_verified=mfa,
    )


def test_support_admin_can_read_and_moderate_only_with_step_up():
    actor = principal(Role.SUPPORT_ADMIN)

    assert allowed(actor, Permission.USERS_READ, account_id="acct-1")
    assert allowed(actor, Permission.USERS_SUSPEND, account_id="acct-1")
    assert allowed(actor, Permission.USERS_REINSTATE, account_id="acct-1")


@pytest.mark.parametrize(
    "permission",
    [Permission.USERS_SUSPEND, Permission.USERS_REINSTATE],
)
def test_support_admin_moderation_requires_step_up(permission):
    actor = principal(Role.SUPPORT_ADMIN, mfa=False)

    assert allowed(actor, Permission.USERS_READ, account_id="acct-1")
    assert not allowed(actor, permission, account_id="acct-1")


def test_auditor_can_read_users_but_cannot_change_user_state():
    actor = principal(Role.AUDITOR)

    assert allowed(actor, Permission.USERS_READ, account_id="acct-1")
    assert not allowed(actor, Permission.USERS_SUSPEND, account_id="acct-1")
    assert not allowed(actor, Permission.USERS_REINSTATE, account_id="acct-1")


@pytest.mark.parametrize(
    "permission",
    [Permission.USERS_READ, Permission.USERS_SUSPEND, Permission.USERS_REINSTATE],
)
def test_user_permissions_are_account_scoped(permission):
    actor = principal(Role.SUPPORT_ADMIN)

    assert not allowed(actor, permission, account_id="acct-2")


def test_unknown_user_permission_fails_closed():
    actor = principal(Role.SUPPORT_ADMIN)

    assert not allowed(actor, "users.delete", account_id="acct-1")

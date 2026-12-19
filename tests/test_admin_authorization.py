from omegaplus_engine.admin.authz import Permission, Principal, Role, allowed


def principal(role, **overrides):
    values = {
        "subject_id": "admin-1",
        "roles": frozenset({role}),
        "account_scopes": frozenset({"account-a"}),
        "active": True,
        "mfa_verified": False,
    }
    values.update(overrides)
    return Principal(**values)


def test_support_admin_is_limited_to_user_support_actions():
    support = principal(Role.SUPPORT_ADMIN)
    assert allowed(support, Permission.USERS_READ, account_id="account-a")
    assert allowed(support, Permission.USERS_SUSPEND, account_id="account-a") is False
    assert allowed(
        principal(Role.SUPPORT_ADMIN, mfa_verified=True),
        Permission.USERS_SUSPEND,
        account_id="account-a",
    )
    assert not allowed(support, Permission.ROLES_ASSIGN, account_id="account-a")


def test_scope_is_enforced_even_when_role_has_permission():
    data_admin = principal(Role.DATA_ADMIN)
    assert allowed(data_admin, Permission.PROVIDERS_READ, account_id="account-a")
    assert not allowed(data_admin, Permission.PROVIDERS_READ, account_id="account-b")


def test_auditor_is_read_only():
    auditor = principal(Role.AUDITOR, mfa_verified=True)
    assert allowed(auditor, Permission.AUDIT_READ, account_id="account-a")
    assert allowed(auditor, Permission.MODELS_READ, account_id="account-a")
    assert not allowed(auditor, Permission.MODELS_RELEASE_APPROVE, account_id="account-a")
    assert not allowed(auditor, Permission.CONFIG_WRITE, account_id="account-a")


def test_inactive_or_missing_principal_is_denied():
    assert not allowed(None, Permission.AUDIT_READ, account_id="account-a")
    assert not allowed(
        principal(Role.SUPER_ADMIN, active=False, mfa_verified=True),
        Permission.CONFIG_WRITE,
        account_id="account-a",
    )


def test_step_up_mfa_is_required_for_high_impact_permissions():
    admin = principal(Role.SUPER_ADMIN)
    assert not allowed(admin, Permission.BILLING_REFUND, account_id="account-a")
    assert allowed(
        principal(Role.SUPER_ADMIN, mfa_verified=True),
        Permission.BILLING_REFUND,
        account_id="account-a",
    )


def test_unknown_permission_and_empty_scope_are_denied():
    admin = principal(Role.SUPER_ADMIN, mfa_verified=True, account_scopes=frozenset({"*"}))
    assert not allowed(admin, "system.root", account_id="account-a")
    assert not allowed(admin, Permission.AUDIT_READ, account_id="")


def test_unknown_role_claim_fails_closed_without_raising():
    malformed = principal(Role.AUDITOR, roles=frozenset({"unknown_admin_role"}))
    assert not allowed(malformed, Permission.AUDIT_READ, account_id="account-a")



def test_malformed_principal_claims_fail_closed():
    malformed = Principal(
        subject_id=123,
        roles=frozenset({Role.SUPER_ADMIN}),
        account_scopes=frozenset({"account-a"}),
        active=True,
        mfa_verified=True,
    )
    assert not allowed(malformed, Permission.AUDIT_READ, account_id="account-a")

    malformed_scope = Principal(
        subject_id="admin-1",
        roles=frozenset({Role.SUPER_ADMIN}),
        account_scopes=frozenset({None}),
        active=True,
        mfa_verified=True,
    )
    assert not allowed(malformed_scope, Permission.AUDIT_READ, account_id="account-a")


def test_non_frozenset_claim_collections_fail_closed():
    malformed = Principal(
        subject_id="admin-1",
        roles={Role.SUPER_ADMIN},
        account_scopes=frozenset({"account-a"}),
        active=True,
        mfa_verified=True,
    )
    assert not allowed(malformed, Permission.AUDIT_READ, account_id="account-a")

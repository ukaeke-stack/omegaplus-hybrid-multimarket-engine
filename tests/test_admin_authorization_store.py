from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.admin.authz import Permission, Principal, Role, allowed
from omegaplus_engine.admin.store import AdminAuthorizationStore


def root_admin():
    return Principal(
        subject_id="root-1",
        roles=frozenset({Role.SUPER_ADMIN}),
        account_scopes=frozenset({"account-a", "account-b"}),
        active=True,
        mfa_verified=True,
    )


def test_role_assignment_is_scoped_and_audited_atomically():
    store = AdminAuthorizationStore()
    event_id = store.assign_role(
        root_admin(),
        target_subject_id="support-1",
        account_id="account-a",
        role=Role.SUPPORT_ADMIN,
        reason="Support team onboarding",
        occurred_at_utc=datetime(2026, 1, 1, tzinfo=timezone.utc),
    )
    principal = store.load_principal(
        "support-1", account_id="account-a", active=True, mfa_verified=False
    )
    assert principal is not None
    assert principal.roles == frozenset({Role.SUPPORT_ADMIN})
    assert principal.account_scopes == frozenset({"account-a"})
    assert allowed(principal, Permission.USERS_READ, account_id="account-a")
    assert not allowed(principal, Permission.USERS_READ, account_id="account-b")
    events = store.list_audit_events(root_admin(), account_id="account-a")
    assert len(events) == 1
    assert events[0]["event_id"] == event_id
    assert events[0]["action"] == "role.assigned"
    store.close()


def test_role_assignment_requires_step_up_authorization():
    store = AdminAuthorizationStore()
    actor = Principal(
        subject_id="root-1", roles=frozenset({Role.SUPER_ADMIN}),
        account_scopes=frozenset({"account-a"}), mfa_verified=False,
    )
    with pytest.raises(PermissionError):
        store.assign_role(
            actor, target_subject_id="support-1", account_id="account-a",
            role=Role.SUPPORT_ADMIN, reason="No MFA",
        )
    assert store.list_audit_events(root_admin(), account_id="account-a") == ()
    store.close()


def test_role_revocation_appends_event_and_removes_only_assignment():
    store = AdminAuthorizationStore()
    store.assign_role(
        root_admin(), target_subject_id="support-1", account_id="account-a",
        role=Role.SUPPORT_ADMIN, reason="Initial grant",
    )
    event_id = store.revoke_role(
        root_admin(), target_subject_id="support-1", account_id="account-a",
        role=Role.SUPPORT_ADMIN, reason="Access no longer required",
    )
    assert store.load_principal(
        "support-1", account_id="account-a", active=True, mfa_verified=False
    ) is None
    events = store.list_audit_events(root_admin(), account_id="account-a")
    assert [event["action"] for event in events] == ["role.assigned", "role.revoked"]
    assert events[-1]["event_id"] == event_id
    store.close()


def test_audit_events_cannot_be_updated_or_deleted():
    store = AdminAuthorizationStore()
    store.assign_role(
        root_admin(), target_subject_id="support-1", account_id="account-a",
        role=Role.SUPPORT_ADMIN, reason="Test audit immutability",
    )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("UPDATE admin_audit_events SET reason = 'changed'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        store._db.execute("DELETE FROM admin_audit_events")
    store.close()


def test_unknown_account_has_no_admin_principal():
    store = AdminAuthorizationStore()
    store.assign_role(
        root_admin(), target_subject_id="support-1", account_id="account-a",
        role=Role.SUPPORT_ADMIN, reason="Single-account grant",
    )
    assert store.load_principal(
        "support-1", account_id="account-b", active=True, mfa_verified=False
    ) is None
    store.close()



def test_store_blocks_self_grants_and_root_role_grants():
    store = AdminAuthorizationStore()
    with pytest.raises(ValueError, match="cannot grant roles to themselves"):
        store.assign_role(
            root_admin(), target_subject_id="root-1", account_id="account-a",
            role=Role.SUPPORT_ADMIN, reason="Self grant attempt",
        )
    with pytest.raises(ValueError, match="non-root"):
        store.assign_role(
            root_admin(), target_subject_id="new-root", account_id="account-a",
            role=Role.SUPER_ADMIN, reason="Root grant attempt",
        )
    assert store.list_audit_events(root_admin(), account_id="account-a") == ()
    store.close()


def test_store_rejects_malformed_actor_and_invalid_reason():
    store = AdminAuthorizationStore()
    with pytest.raises(PermissionError):
        store.assign_role(
            None, target_subject_id="support-1", account_id="account-a",
            role=Role.SUPPORT_ADMIN, reason="No actor",
        )
    with pytest.raises(ValueError, match="reason is required"):
        store.assign_role(
            root_admin(), target_subject_id="support-1", account_id="account-a",
            role=Role.SUPPORT_ADMIN, reason=" ",
        )
    assert store.list_audit_events(root_admin(), account_id="account-a") == ()
    store.close()


def test_audit_reads_require_scoped_permission():
    store = AdminAuthorizationStore()
    store.assign_role(
        root_admin(), target_subject_id="support-1", account_id="account-a",
        role=Role.SUPPORT_ADMIN, reason="Audit read authorization test",
    )
    support = store.load_principal(
        "support-1", account_id="account-a", active=True, mfa_verified=False
    )
    assert support is not None
    assert len(store.list_audit_events(support, account_id="account-a")) == 1
    with pytest.raises(PermissionError):
        store.list_audit_events(support, account_id="account-b")
    with pytest.raises(PermissionError):
        store.list_audit_events(None, account_id="account-a")
    store.close()


def test_role_assignment_rolls_back_if_audit_append_fails():
    store = AdminAuthorizationStore()
    store._db.execute("""
        CREATE TRIGGER reject_test_audit
        BEFORE INSERT ON admin_audit_events
        WHEN NEW.target_subject_id = 'blocked-target'
        BEGIN SELECT RAISE(ABORT, 'simulated audit storage failure'); END;
    """)
    with pytest.raises(sqlite3.IntegrityError, match="simulated audit storage failure"):
        store.assign_role(
            root_admin(), target_subject_id="blocked-target", account_id="account-a",
            role=Role.SUPPORT_ADMIN, reason="Verify atomic audit requirement",
        )
    assert store.load_principal(
        "blocked-target", account_id="account-a", active=True, mfa_verified=False
    ) is None
    assert store.list_audit_events(root_admin(), account_id="account-a") == ()
    store.close()

from __future__ import annotations

import hashlib
import threading

import pytest

from omegaplus_engine.data.reviewer_auth import (
    ReviewerAccountStore, ReviewerAuthenticationError, ReviewerPrincipal,
)


def test_one_time_admin_bootstrap_and_reviewer_permissions():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        assert store.authenticate("root-admin", "root-admin-unique-passphrase") == admin
        with pytest.raises(ReviewerAuthenticationError, match="bootstrap is already closed"):
            store.bootstrap_admin("second-admin", "another-unique-passphrase")
        reviewer = store.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        principal = store.authenticate("reviewer-01", "long-and-unique-passphrase")
        assert principal == reviewer
        store.require_permission(principal, "identity_candidates:approve")
        with pytest.raises(ReviewerAuthenticationError):
            store.require_permission(principal, "reviewers:manage")
    finally:
        store.close()


def test_viewer_cannot_approve_identity_candidates():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        store.create_account(
            "viewer-01", "long-and-unique-passphrase", "viewer", provisioned_by=admin
        )
        viewer = store.authenticate("viewer-01", "long-and-unique-passphrase")
        store.require_permission(viewer, "identity_candidates:read")
        with pytest.raises(ReviewerAuthenticationError):
            store.require_permission(viewer, "identity_candidates:approve")
    finally:
        store.close()


def test_forged_or_foreign_store_principal_cannot_manage_accounts():
    first, second = ReviewerAccountStore(), ReviewerAccountStore()
    try:
        admin = first.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        foreign = second.bootstrap_admin("other-admin", "other-admin-unique-passphrase")
        forged = ReviewerPrincipal("root-admin", "admin", object())
        for principal in (foreign, forged):
            with pytest.raises(ReviewerAuthenticationError):
                first.create_account(
                    "reviewer-01", "long-and-unique-passphrase", "reviewer",
                    provisioned_by=principal,
                )
        with pytest.raises(ReviewerAuthenticationError):
            first.create_account(
                "reviewer-01", "long-and-unique-passphrase", "reviewer",
                provisioned_by=ReviewerPrincipal("root-admin", "admin", object()),
            )
    finally:
        first.close()
        second.close()


def test_bad_password_unknown_user_and_disabled_account_fail_closed():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        store.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer", provisioned_by=admin
        )
        assert store.authenticate("reviewer-01", "wrong-passphrase") is None
        assert store.authenticate("unknown-user", "wrong-passphrase") is None
        store.set_active("reviewer-01", False, actor=admin)
        assert store.authenticate("reviewer-01", "long-and-unique-passphrase") is None
    finally:
        store.close()


def test_non_admin_cannot_provision_and_weak_password_is_rejected():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        reviewer = store.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer", provisioned_by=admin
        )
        with pytest.raises(ReviewerAuthenticationError):
            store.create_account(
                "other-reviewer", "long-and-unique-passphrase", "reviewer",
                provisioned_by=reviewer,
            )
        with pytest.raises(ValueError, match="14 to 1024"):
            store.create_account("weak-user", "weak", "viewer", provisioned_by=admin)
    finally:
        store.close()


def test_admin_bootstrap_is_atomic_across_independent_store_instances(tmp_path):
    database = tmp_path / "reviewers.sqlite3"
    stores = [ReviewerAccountStore(database), ReviewerAccountStore(database)]
    barrier = threading.Barrier(2)
    outcomes = []

    def bootstrap(index):
        barrier.wait()
        try:
            outcomes.append(("success", stores[index].bootstrap_admin(
                f"root-admin-{index}", "root-admin-unique-passphrase"
            )))
        except ReviewerAuthenticationError:
            outcomes.append(("closed", None))

    threads = [threading.Thread(target=bootstrap, args=(i,)) for i in range(2)]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)
        assert all(not thread.is_alive() for thread in threads)
        assert sorted(kind for kind, _ in outcomes) == ["closed", "success"]
        check = ReviewerAccountStore(database)
        try:
            assert check._db.execute(
                "SELECT COUNT(*) FROM reviewer_accounts WHERE role='admin'"
            ).fetchone()[0] == 1
        finally:
            check.close()
    finally:
        for store in stores:
            store.close()


def test_last_active_admin_cannot_be_deactivated():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        with pytest.raises(ReviewerAuthenticationError, match="last active administrator"):
            store.set_active("root-admin", False, actor=admin)
        assert store.authenticate("root-admin", "root-admin-unique-passphrase") is not None
    finally:
        store.close()


def test_authentication_rejects_oversized_password_without_derivation():
    store = ReviewerAccountStore()
    try:
        store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        assert store.authenticate("root-admin", "x" * 1025) is None
        assert store.authenticate("x" * 65, "root-admin-unique-passphrase") is None
    finally:
        store.close()


def test_previously_issued_principal_is_revoked_after_deactivation():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        store.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        reviewer = store.authenticate("reviewer-01", "long-and-unique-passphrase")
        store.require_permission(reviewer, "identity_candidates:approve")
        store.set_active("reviewer-01", False, actor=admin)
        with pytest.raises(ReviewerAuthenticationError, match="inactive"):
            store.require_permission(reviewer, "identity_candidates:approve")
    finally:
        store.close()


def test_stale_admin_principal_cannot_manage_accounts_after_deactivation():
    store = ReviewerAccountStore()
    try:
        first = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        second = store.create_account(
            "second-admin", "second-admin-unique-passphrase", "admin",
            provisioned_by=first,
        )
        store.set_active("root-admin", False, actor=second)
        with pytest.raises(ReviewerAuthenticationError, match="inactive"):
            store.create_account(
                "new-reviewer", "new-reviewer-unique-passphrase", "reviewer",
                provisioned_by=first,
            )
    finally:
        store.close()


def test_security_audit_is_append_only_and_admin_read_only():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        store.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        reviewer = store.authenticate("reviewer-01", "long-and-unique-passphrase")
        assert reviewer is not None
        events = store.audit_events(admin)
        assert [event["event_type"] for event in events[:3]] == [
            "login", "account_created", "admin_bootstrap"
        ]
        with pytest.raises(ReviewerAuthenticationError):
            store.audit_events(reviewer)
        with pytest.raises(ValueError, match="limit"):
            store.audit_events(admin, limit=1001)
        with pytest.raises(Exception, match="append-only"):
            store._db.execute(
                "UPDATE reviewer_auth_audit SET outcome='tampered' WHERE event_id=1"
            )
        with pytest.raises(Exception, match="append-only"):
            store._db.execute("DELETE FROM reviewer_auth_audit WHERE event_id=1")
    finally:
        store.close()


def test_stale_admin_cannot_create_account_after_deactivation():
    store = ReviewerAccountStore()
    try:
        first = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        second = store.create_account(
            "second-admin", "second-admin-unique-passphrase", "admin",
            provisioned_by=first,
        )
        store.set_active("root-admin", False, actor=second)
        with pytest.raises(ReviewerAuthenticationError, match="inactive"):
            store.create_account(
                "late-reviewer", "late-reviewer-unique-passphrase", "reviewer",
                provisioned_by=first,
            )
        assert store.authenticate("late-reviewer", "late-reviewer-unique-passphrase") is None
    finally:
        store.close()


def test_deactivated_admin_cannot_read_audit_events_with_stale_principal():
    store = ReviewerAccountStore()
    try:
        first = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        second = store.create_account(
            "second-admin", "second-admin-unique-passphrase", "admin",
            provisioned_by=first,
        )
        store.set_active("root-admin", False, actor=second)
        with pytest.raises(ReviewerAuthenticationError, match="inactive"):
            store.audit_events(first)
        assert store.audit_events(second)
    finally:
        store.close()


def test_opaque_reviewer_session_lifecycle_and_expiry():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        token = store.create_session(admin, ttl_seconds=120, now_epoch=1000)
        stored_hash = store._db.execute(
            "SELECT token_hash FROM reviewer_sessions"
        ).fetchone()["token_hash"]
        assert token
        assert stored_hash == hashlib.sha256(token.encode("ascii")).hexdigest()
        assert token != stored_hash
        principal = store.authenticate_session(token, now_epoch=1001)
        assert principal is not None
        store.require_permission(principal, "reviewers:manage")
        assert store.authenticate_session(token, now_epoch=1120) is None
        assert store.revoke_session(token, now_epoch=1010) is True
        assert store.authenticate_session(token, now_epoch=1011) is None
        assert store.revoke_session(token, now_epoch=1012) is False
    finally:
        store.close()


def test_reviewer_sessions_are_invalidated_by_account_deactivation_and_role_change():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        reviewer = store.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        token = store.create_session(reviewer, now_epoch=2000)
        assert store.authenticate_session(token, now_epoch=2001) is not None
        store.set_active("reviewer-01", False, actor=admin)
        assert store.authenticate_session(token, now_epoch=2002) is None
    finally:
        store.close()



def test_session_revocation_is_atomic_across_independent_store_instances(tmp_path):
    database = tmp_path / "reviewer-sessions.sqlite3"
    first, second = ReviewerAccountStore(database), ReviewerAccountStore(database)
    barrier = threading.Barrier(2)
    outcomes = []

    try:
        admin = first.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        token = first.create_session(admin, now_epoch=5000)

        def revoke(store):
            barrier.wait()
            outcomes.append(store.revoke_session(token, now_epoch=5010))

        threads = [
            threading.Thread(target=revoke, args=(first,)),
            threading.Thread(target=revoke, args=(second,)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=10)

        assert all(not thread.is_alive() for thread in threads)
        assert sorted(outcomes) == [False, True]
        events = first.audit_events(admin, limit=100)
        assert sum(event["event_type"] == "session_revoked" for event in events) == 1
    finally:
        first.close()
        second.close()


def test_reviewer_session_ttl_and_token_validation():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        for ttl in (0, 59, 86401, True):
            with pytest.raises(ValueError):
                store.create_session(admin, ttl_seconds=ttl, now_epoch=10)
        assert store.authenticate_session("bad-token", now_epoch=10) is None
        assert store.revoke_session("bad-token", now_epoch=10) is False
    finally:
        store.close()

@pytest.mark.parametrize("bad_epoch", [True, False, "1000", float("nan"), float("inf"), -1])
def test_session_timestamp_inputs_fail_closed_or_raise_consistently(bad_epoch):
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        token = store.create_session(admin, now_epoch=1000)

        with pytest.raises(ValueError, match="epoch timestamp"):
            store.create_session(admin, now_epoch=bad_epoch)
        with pytest.raises(ValueError, match="epoch timestamp"):
            store.revoke_session(token, now_epoch=bad_epoch)
        assert store.authenticate_session(token, now_epoch=bad_epoch) is None
    finally:
        store.close()


def test_session_timestamp_accepts_zero_and_numeric_epoch_values():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        token = store.create_session(admin, now_epoch=0)
        assert store.authenticate_session(token, now_epoch=1) is not None
        assert store.revoke_session(token, now_epoch=2) is True
        assert store.authenticate_session(token, now_epoch=2) is None
    finally:
        store.close()

def test_audit_events_can_be_read_through_admin_session_only():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        reviewer = store.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        admin_token = store.create_session(admin, now_epoch=3000)
        reviewer_token = store.create_session(reviewer, now_epoch=3000)

        events = store.audit_events_with_session(admin_token, now_epoch=3001)
        assert events
        assert events[0]["event_type"] == "session_created"

        with pytest.raises(ReviewerAuthenticationError, match="permission denied"):
            store.audit_events_with_session(reviewer_token, now_epoch=3001)

        assert store.revoke_session(admin_token, now_epoch=3002) is True
        with pytest.raises(ReviewerAuthenticationError, match="invalid, expired or revoked"):
            store.audit_events_with_session(admin_token, now_epoch=3003)
    finally:
        store.close()


def test_audit_session_read_rechecks_current_admin_role_and_expiry():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        second = store.create_account(
            "second-admin", "second-admin-unique-passphrase", "admin",
            provisioned_by=admin,
        )
        token = store.create_session(admin, ttl_seconds=60, now_epoch=4000)

        with pytest.raises(ReviewerAuthenticationError, match="invalid, expired or revoked"):
            store.audit_events_with_session(token, now_epoch=4060)

        token = store.create_session(admin, now_epoch=5000)
        store.set_active("root-admin", False, actor=second)
        with pytest.raises(ReviewerAuthenticationError, match="invalid, expired or revoked"):
            store.audit_events_with_session(token, now_epoch=5001)
    finally:
        store.close()


def test_audit_session_rejects_invalid_limits():
    store = ReviewerAccountStore()
    try:
        admin = store.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        token = store.create_session(admin, now_epoch=6000)
        with pytest.raises(ValueError, match="limit"):
            store.audit_events_with_session(token, limit=1001, now_epoch=6001)
    finally:
        store.close()

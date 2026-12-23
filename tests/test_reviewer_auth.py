from __future__ import annotations

import pytest

from omegaplus_engine.data.reviewer_auth import (
    ReviewerAccountStore,
    ReviewerAuthenticationError,
    ReviewerPrincipal,
    require_reviewer_permission,
)


def test_admin_can_provision_reviewer_and_reviewer_can_approve():
    store = ReviewerAccountStore()
    admin = ReviewerPrincipal("root-admin", "admin")
    try:
        created = store.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        principal = store.authenticate("reviewer-01", "long-and-unique-passphrase")
        assert principal == created
        require_reviewer_permission(principal, "identity_candidates:approve")
        with pytest.raises(ReviewerAuthenticationError):
            require_reviewer_permission(principal, "reviewers:manage")
    finally:
        store.close()


def test_viewer_cannot_approve_identity_candidates():
    store = ReviewerAccountStore()
    admin = ReviewerPrincipal("root-admin", "admin")
    try:
        store.create_account(
            "viewer-01", "long-and-unique-passphrase", "viewer",
            provisioned_by=admin,
        )
        viewer = store.authenticate("viewer-01", "long-and-unique-passphrase")
        assert viewer is not None
        require_reviewer_permission(viewer, "identity_candidates:read")
        with pytest.raises(ReviewerAuthenticationError):
            require_reviewer_permission(viewer, "identity_candidates:approve")
    finally:
        store.close()


def test_non_admin_cannot_provision_accounts():
    store = ReviewerAccountStore()
    reviewer = ReviewerPrincipal("reviewer-01", "reviewer")
    try:
        with pytest.raises(ReviewerAuthenticationError):
            store.create_account(
                "other-reviewer", "long-and-unique-passphrase", "reviewer",
                provisioned_by=reviewer,
            )
    finally:
        store.close()


def test_bad_password_unknown_user_and_disabled_account_fail_closed():
    store = ReviewerAccountStore()
    admin = ReviewerPrincipal("root-admin", "admin")
    try:
        store.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        assert store.authenticate("reviewer-01", "wrong-passphrase") is None
        assert store.authenticate("unknown-user", "wrong-passphrase") is None
        store.set_active("reviewer-01", False, actor=admin)
        assert store.authenticate("reviewer-01", "long-and-unique-passphrase") is None
    finally:
        store.close()


def test_account_creation_rejects_weak_password_and_duplicate_username():
    store = ReviewerAccountStore()
    admin = ReviewerPrincipal("root-admin", "admin")
    try:
        with pytest.raises(ValueError, match="14 to 1024"):
            store.create_account("reviewer-01", "weak", "reviewer", provisioned_by=admin)
        store.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        with pytest.raises(ValueError, match="already exists"):
            store.create_account(
                "reviewer-01", "another-long-unique-passphrase", "viewer",
                provisioned_by=admin,
            )
    finally:
        store.close()

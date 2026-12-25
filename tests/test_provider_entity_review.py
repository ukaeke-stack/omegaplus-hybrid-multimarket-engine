from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
from omegaplus_engine.data.provider_entity_review import approve_provider_entity_candidate
from omegaplus_engine.sports.identity import ProviderEntityReference


NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)


def candidate(store, external_id="42", label="Arsenal"):
    ref = ProviderEntityReference(
        "api-football", "football", "participant", external_id, "api-football-v3"
    )
    return store.record(
        ref,
        display_name=label,
        source_fixture_id="api-football:fixture:123",
        evidence_reference="api-football:fixture:123",
        observed_at_utc=NOW,
    )


def test_review_requires_explicit_reviewer_and_independent_evidence():
    candidates = ProviderEntityCandidateStore()
    mappings = EntityMappingStore()
    item = candidate(candidates)
    with pytest.raises(ValueError, match="reviewer_id"):
        approve_provider_entity_candidate(
            candidates, mappings, item["candidate_id"], canonical_id="arsenal",
            reviewer_id=" ", reviewed_at_utc=NOW,
            review_evidence_reference="review-ticket-1",
        )
    with pytest.raises(ValueError, match="review_evidence_reference"):
        approve_provider_entity_candidate(
            candidates, mappings, item["candidate_id"], canonical_id="arsenal",
            reviewer_id="reviewer-1", reviewed_at_utc=NOW,
            review_evidence_reference=" ",
        )


def test_explicit_review_activates_mapping_and_preserves_candidate():
    candidates = ProviderEntityCandidateStore()
    mappings = EntityMappingStore()
    item = candidate(candidates)
    result = approve_provider_entity_candidate(
        candidates, mappings, item["candidate_id"], canonical_id="arsenal",
        reviewer_id="reviewer-1", reviewed_at_utc=NOW,
        review_evidence_reference="independent-review:evidence-42",
    )
    ref = ProviderEntityReference(
        "api-football", "football", "participant", "42", "api-football-v3"
    )
    assert result["verified"] is True
    assert mappings.verified_mapping(ref) == "football:participant:arsenal"
    assert candidates.get_candidate(item["candidate_id"])["display_name"] == "Arsenal"


def test_conflicting_human_review_is_quarantined_by_mapping_ledger():
    candidates = ProviderEntityCandidateStore()
    mappings = EntityMappingStore()
    item = candidate(candidates)
    kwargs = dict(
        reviewer_id="reviewer-1", reviewed_at_utc=NOW,
        review_evidence_reference="independent-review:evidence-42",
    )
    first = approve_provider_entity_candidate(
        candidates, mappings, item["candidate_id"], canonical_id="arsenal", **kwargs
    )
    second = approve_provider_entity_candidate(
        candidates, mappings, item["candidate_id"], canonical_id="arsenal-women", **kwargs
    )
    assert first["decision"]["status"] == "verified"
    assert second["decision"]["status"] == "quarantined"
    ref = ProviderEntityReference(
        "api-football", "football", "participant", "42", "api-football-v3"
    )
    assert mappings.verified_mapping(ref) == "football:participant:arsenal"


def test_unknown_candidate_and_naive_review_time_fail_closed():
    candidates = ProviderEntityCandidateStore()
    mappings = EntityMappingStore()
    with pytest.raises(KeyError, match="unknown provider entity candidate"):
        approve_provider_entity_candidate(
            candidates, mappings, 999, canonical_id="arsenal",
            reviewer_id="reviewer-1", reviewed_at_utc=NOW,
            review_evidence_reference="review-42",
        )
    item = candidate(candidates)
    with pytest.raises(ValueError, match="timezone-aware"):
        approve_provider_entity_candidate(
            candidates, mappings, item["candidate_id"], canonical_id="arsenal",
            reviewer_id="reviewer-1", reviewed_at_utc=datetime(2026, 12, 23),
            review_evidence_reference="review-42",
        )


def test_authenticated_review_uses_authenticated_username_not_caller_input():
    from omegaplus_engine.data.reviewer_auth import ReviewerAccountStore
    from omegaplus_engine.data.provider_entity_review import (
        approve_provider_entity_candidate_as_reviewer,
    )

    candidates, mappings, accounts = (
        ProviderEntityCandidateStore(), EntityMappingStore(), ReviewerAccountStore()
    )
    try:
        admin = accounts.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        accounts.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        principal = accounts.authenticate("reviewer-01", "long-and-unique-passphrase")
        item = candidate(candidates)
        result = approve_provider_entity_candidate_as_reviewer(
            candidates, mappings, accounts, principal, item["candidate_id"],
            canonical_id="arsenal", reviewed_at_utc=NOW,
            review_evidence_reference="independent-review:ticket-42",
        )
        assert result["reviewer_id"] == "reviewer-01"
        assert result["verified"] is True
    finally:
        candidates.close()
        mappings.close()
        accounts.close()


def test_viewer_and_foreign_store_principal_cannot_approve():
    from omegaplus_engine.data.reviewer_auth import (
        ReviewerAccountStore, ReviewerAuthenticationError,
    )
    from omegaplus_engine.data.provider_entity_review import (
        approve_provider_entity_candidate_as_reviewer,
    )

    candidates, mappings = ProviderEntityCandidateStore(), EntityMappingStore()
    accounts, foreign_accounts = ReviewerAccountStore(), ReviewerAccountStore()
    try:
        admin = accounts.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        accounts.create_account(
            "viewer-01", "long-and-unique-passphrase", "viewer", provisioned_by=admin
        )
        viewer = accounts.authenticate("viewer-01", "long-and-unique-passphrase")
        item = candidate(candidates)
        with pytest.raises(ReviewerAuthenticationError):
            approve_provider_entity_candidate_as_reviewer(
                candidates, mappings, accounts, viewer, item["candidate_id"],
                canonical_id="arsenal", reviewed_at_utc=NOW,
                review_evidence_reference="independent-review:ticket-42",
            )
        foreign_admin = foreign_accounts.bootstrap_admin(
            "foreign-admin", "foreign-admin-unique-passphrase"
        )
        with pytest.raises(ReviewerAuthenticationError):
            approve_provider_entity_candidate_as_reviewer(
                candidates, mappings, accounts, foreign_admin, item["candidate_id"],
                canonical_id="arsenal", reviewed_at_utc=NOW,
                review_evidence_reference="independent-review:ticket-42",
            )
    finally:
        candidates.close()
        mappings.close()
        accounts.close()
        foreign_accounts.close()

def test_session_authenticated_review_rejects_expired_revoked_and_deactivated_sessions():
    from omegaplus_engine.data.reviewer_auth import ReviewerAccountStore
    from omegaplus_engine.data.provider_entity_review import (
        approve_provider_entity_candidate_with_session,
    )

    candidates, mappings, accounts = (
        ProviderEntityCandidateStore(), EntityMappingStore(), ReviewerAccountStore()
    )
    try:
        admin = accounts.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        reviewer = accounts.create_account(
            "reviewer-01", "long-and-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        item = candidate(candidates)

        expired = accounts.create_session(reviewer, ttl_seconds=60, now_epoch=1000)
        with pytest.raises(PermissionError, match="invalid, expired or revoked"):
            approve_provider_entity_candidate_with_session(
                candidates, mappings, accounts, expired, item["candidate_id"],
                canonical_id="arsenal", reviewed_at_utc=NOW,
                review_evidence_reference="independent-review:expired",
                now_epoch=1060,
            )

        revoked = accounts.create_session(reviewer, now_epoch=2000)
        assert accounts.revoke_session(revoked, now_epoch=2001) is True
        with pytest.raises(PermissionError, match="invalid, expired or revoked"):
            approve_provider_entity_candidate_with_session(
                candidates, mappings, accounts, revoked, item["candidate_id"],
                canonical_id="arsenal", reviewed_at_utc=NOW,
                review_evidence_reference="independent-review:revoked",
                now_epoch=2002,
            )

        deactivated = accounts.create_session(reviewer, now_epoch=3000)
        accounts.set_active("reviewer-01", False, actor=admin)
        with pytest.raises(PermissionError, match="invalid, expired or revoked"):
            approve_provider_entity_candidate_with_session(
                candidates, mappings, accounts, deactivated, item["candidate_id"],
                canonical_id="arsenal", reviewed_at_utc=NOW,
                review_evidence_reference="independent-review:deactivated",
                now_epoch=3001,
            )
        assert mappings.verified_mapping(
            ProviderEntityReference(
                "api-football", "football", "participant", "42", "api-football-v3"
            )
        ) is None
    finally:
        candidates.close()
        mappings.close()
        accounts.close()


def test_session_authenticated_review_uses_live_reviewer_identity():
    from omegaplus_engine.data.reviewer_auth import ReviewerAccountStore
    from omegaplus_engine.data.provider_entity_review import (
        approve_provider_entity_candidate_with_session,
    )

    candidates, mappings, accounts = (
        ProviderEntityCandidateStore(), EntityMappingStore(), ReviewerAccountStore()
    )
    try:
        admin = accounts.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        reviewer = accounts.create_account(
            "reviewer-02", "another-unique-passphrase", "reviewer",
            provisioned_by=admin,
        )
        token = accounts.create_session(reviewer, now_epoch=4000)
        item = candidate(candidates)
        result = approve_provider_entity_candidate_with_session(
            candidates, mappings, accounts, token, item["candidate_id"],
            canonical_id="arsenal", reviewed_at_utc=NOW,
            review_evidence_reference="independent-review:session-42",
            now_epoch=4001,
        )
        assert result["reviewer_id"] == "reviewer-02"
        assert result["verified"] is True
    finally:
        candidates.close()
        mappings.close()
        accounts.close()

def test_session_candidate_listing_is_read_authorized_and_paginated():
    from omegaplus_engine.data.reviewer_auth import ReviewerAccountStore
    from omegaplus_engine.data.provider_entity_review import (
        list_provider_entity_candidates_with_session,
    )

    candidates, accounts = ProviderEntityCandidateStore(), ReviewerAccountStore()
    try:
        admin = accounts.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        viewer = accounts.create_account(
            "viewer-01", "viewer-unique-long-passphrase", "viewer",
            provisioned_by=admin,
        )
        token = accounts.create_session(viewer, now_epoch=1000)
        ids = [
            candidate(candidates, external_id=str(number), label=f"Team {number}")["candidate_id"]
            for number in (1, 2, 3)
        ]

        first = list_provider_entity_candidates_with_session(
            candidates, accounts, token,
            provider_id="api-football", sport_id="football",
            provider_namespace="api-football-v3", limit=2, now_epoch=1001,
        )
        assert [item["candidate_id"] for item in first["items"]] == ids[:2]
        assert first["has_more"] is True
        assert first["next_after_candidate_id"] == ids[1]

        second = list_provider_entity_candidates_with_session(
            candidates, accounts, token,
            provider_id="api-football", sport_id="football",
            provider_namespace="api-football-v3",
            after_candidate_id=first["next_after_candidate_id"],
            limit=2, now_epoch=1001,
        )
        assert [item["candidate_id"] for item in second["items"]] == ids[2:]
        assert second["has_more"] is False
        assert second["next_after_candidate_id"] is None

        accounts.revoke_session(token, now_epoch=1002)
        with pytest.raises(PermissionError, match="invalid, expired or revoked"):
            list_provider_entity_candidates_with_session(
                candidates, accounts, token,
                provider_id="api-football", sport_id="football",
                provider_namespace="api-football-v3", now_epoch=1003,
            )
    finally:
        candidates.close()
        accounts.close()


def test_candidate_page_rejects_invalid_bounds_and_isolates_namespace():
    candidates = ProviderEntityCandidateStore()
    try:
        candidate(candidates)
        with pytest.raises(ValueError, match="limit"):
            candidates.candidates_page(
                provider_id="api-football", sport_id="football",
                provider_namespace="api-football-v3", limit=101,
            )
        with pytest.raises(ValueError, match="after_candidate_id"):
            candidates.candidates_page(
                provider_id="api-football", sport_id="football",
                provider_namespace="api-football-v3", after_candidate_id=True,
            )
        assert candidates.candidates_page(
            provider_id="api-football", sport_id="football",
            provider_namespace="different-provider-version",
        ) == []
    finally:
        candidates.close()

def test_candidate_listing_does_not_advertise_empty_followup_page():
    from omegaplus_engine.data.reviewer_auth import ReviewerAccountStore
    from omegaplus_engine.data.provider_entity_review import (
        list_provider_entity_candidates_with_session,
    )

    candidates, accounts = ProviderEntityCandidateStore(), ReviewerAccountStore()
    try:
        admin = accounts.bootstrap_admin("root-admin", "root-admin-unique-passphrase")
        viewer = accounts.create_account(
            "viewer-01", "viewer-unique-long-passphrase", "viewer",
            provisioned_by=admin,
        )
        token = accounts.create_session(viewer, now_epoch=7000)
        candidate(candidates, external_id="single", label="Single team")

        page = list_provider_entity_candidates_with_session(
            candidates, accounts, token,
            provider_id="api-football", sport_id="football",
            provider_namespace="api-football-v3", limit=1, now_epoch=7001,
        )
        assert page["count"] == 1
        assert page["has_more"] is False
        assert page["next_after_candidate_id"] is None
    finally:
        candidates.close()
        accounts.close()

def test_candidate_page_with_more_uses_one_bounded_lookahead():
    candidates = ProviderEntityCandidateStore()
    try:
        ids = [
            candidate(candidates, external_id=str(number), label=f"Team {number}")["candidate_id"]
            for number in (10, 11, 12)
        ]
        first, has_more = candidates.candidates_page_with_more(
            provider_id="api-football", sport_id="football",
            provider_namespace="api-football-v3", limit=2,
        )
        assert [item["candidate_id"] for item in first] == ids[:2]
        assert has_more is True

        last, has_more = candidates.candidates_page_with_more(
            provider_id="api-football", sport_id="football",
            provider_namespace="api-football-v3",
            after_candidate_id=ids[1], limit=2,
        )
        assert [item["candidate_id"] for item in last] == ids[2:]
        assert has_more is False
    finally:
        candidates.close()

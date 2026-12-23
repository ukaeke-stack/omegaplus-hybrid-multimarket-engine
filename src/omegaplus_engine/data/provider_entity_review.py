"""Explicit human-review boundary for provider entity candidates."""
from __future__ import annotations

from datetime import datetime

from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
from omegaplus_engine.sports.identity import (
    CanonicalEntityIdentity,
    EntityMapping,
    ProviderEntityReference,
)


def approve_provider_entity_candidate(
    candidate_store: ProviderEntityCandidateStore,
    mapping_store: EntityMappingStore,
    candidate_id: int,
    *,
    canonical_id: str,
    reviewer_id: str,
    reviewed_at_utc: datetime,
    review_evidence_reference: str,
) -> dict[str, object]:
    """Record a human-reviewed mapping; candidate labels never choose the target.

    The caller must supply the canonical ID and review evidence. The candidate
    ledger remains unchanged; the separate mapping ledger stores the decision.
    Conflicting verified targets are quarantined by EntityMappingStore.
    """
    if not isinstance(candidate_store, ProviderEntityCandidateStore):
        raise TypeError("candidate_store must be a ProviderEntityCandidateStore")
    if not isinstance(mapping_store, EntityMappingStore):
        raise TypeError("mapping_store must be an EntityMappingStore")
    if not isinstance(reviewer_id, str) or not reviewer_id.strip():
        raise ValueError("reviewer_id must be non-empty")
    if not isinstance(review_evidence_reference, str) or not review_evidence_reference.strip():
        raise ValueError("review_evidence_reference must be non-empty")
    if not isinstance(reviewed_at_utc, datetime) or reviewed_at_utc.tzinfo is None or reviewed_at_utc.utcoffset() is None:
        raise ValueError("reviewed_at_utc must be timezone-aware")

    candidate = candidate_store.get_candidate(candidate_id)
    if candidate is None:
        raise KeyError(f"unknown provider entity candidate: {candidate_id}")
    reference = ProviderEntityReference(
        provider_id=str(candidate["provider_id"]),
        sport_id=str(candidate["sport_id"]),
        entity_type=str(candidate["entity_type"]),
        external_id=str(candidate["external_id"]),
        provider_namespace=str(candidate["provider_namespace"]),
    )
    identity = CanonicalEntityIdentity(
        sport_id=reference.sport_id,
        entity_type=reference.entity_type,
        canonical_id=canonical_id,
    )
    mapping = EntityMapping(reference, identity, "human-reviewed-v1")
    decision = mapping_store.record(
        mapping,
        status="verified",
        evidence_reference=review_evidence_reference.strip(),
        reviewer_id=reviewer_id.strip(),
        reviewed_at_utc=reviewed_at_utc,
    )
    return {
        "candidate_id": candidate_id,
        "provider_key": reference.key,
        "canonical_key": identity.key,
        "reviewer_id": reviewer_id.strip(),
        "reviewed_at_utc": reviewed_at_utc,
        "decision": decision,
        "verified": decision["status"] == "verified",
    }


def approve_provider_entity_candidate_as_reviewer(
    candidate_store: ProviderEntityCandidateStore,
    mapping_store: EntityMappingStore,
    account_store,
    principal,
    candidate_id: int,
    *,
    canonical_id: str,
    reviewed_at_utc: datetime,
    review_evidence_reference: str,
) -> dict[str, object]:
    """Authorize a review from a store-issued principal; derive reviewer ID.

    This is the authenticated application-service entry point. Do not expose
    the lower-level reviewer_id-taking helper directly over a network API.
    """
    from omegaplus_engine.data.reviewer_auth import ReviewerAccountStore

    if not isinstance(account_store, ReviewerAccountStore):
        raise TypeError("account_store must be a ReviewerAccountStore")
    account_store.require_permission(principal, "identity_candidates:approve")
    return approve_provider_entity_candidate(
        candidate_store, mapping_store, candidate_id,
        canonical_id=canonical_id,
        reviewer_id=principal.username,
        reviewed_at_utc=reviewed_at_utc,
        review_evidence_reference=review_evidence_reference,
    )

def approve_provider_entity_candidate_with_session(
    candidate_store: ProviderEntityCandidateStore,
    mapping_store: EntityMappingStore,
    account_store,
    session_token: str,
    candidate_id: int,
    *,
    canonical_id: str,
    reviewed_at_utc: datetime,
    review_evidence_reference: str,
    now_epoch: float | None = None,
) -> dict[str, object]:
    """Approve a candidate only after resolving a live, unrevoked reviewer session.

    This is a transport-neutral session boundary for an eventual HTTP handler.
    Cookie parsing, CSRF validation and rate limiting remain transport duties.
    """
    from omegaplus_engine.data.reviewer_auth import ReviewerAccountStore

    if not isinstance(account_store, ReviewerAccountStore):
        raise TypeError("account_store must be a ReviewerAccountStore")
    principal = account_store.authenticate_session(session_token, now_epoch=now_epoch)
    if principal is None:
        raise PermissionError("reviewer session is invalid, expired or revoked")
    return approve_provider_entity_candidate_as_reviewer(
        candidate_store, mapping_store, account_store, principal, candidate_id,
        canonical_id=canonical_id,
        reviewed_at_utc=reviewed_at_utc,
        review_evidence_reference=review_evidence_reference,
    )

def list_provider_entity_candidates_with_session(
    candidate_store: ProviderEntityCandidateStore,
    account_store,
    session_token: str,
    *,
    provider_id: str,
    sport_id: str,
    provider_namespace: str,
    after_candidate_id: int = 0,
    limit: int = 50,
    now_epoch: float | None = None,
) -> dict[str, object]:
    """Read a bounded candidate page after resolving a live reviewer session.

    This application-service boundary does not implement HTTP cookie parsing,
    CSRF protection, request throttling, or transport-level response filtering.
    """
    from omegaplus_engine.data.reviewer_auth import ReviewerAccountStore

    if not isinstance(candidate_store, ProviderEntityCandidateStore):
        raise TypeError("candidate_store must be a ProviderEntityCandidateStore")
    if not isinstance(account_store, ReviewerAccountStore):
        raise TypeError("account_store must be a ReviewerAccountStore")
    principal = account_store.authenticate_session(session_token, now_epoch=now_epoch)
    if principal is None:
        raise PermissionError("reviewer session is invalid, expired or revoked")
    account_store.require_permission(principal, "identity_candidates:read")
    items = candidate_store.candidates_page(
        provider_id=provider_id,
        sport_id=sport_id,
        provider_namespace=provider_namespace,
        after_candidate_id=after_candidate_id,
        limit=limit,
    )
    has_more = bool(items) and candidate_store.has_candidates_after(
        provider_id=provider_id,
        sport_id=sport_id,
        provider_namespace=provider_namespace,
        after_candidate_id=int(items[-1]["candidate_id"]),
    )
    next_after = int(items[-1]["candidate_id"]) if has_more else None
    return {
        "items": items,
        "count": len(items),
        "has_more": has_more,
        "next_after_candidate_id": next_after,
    }

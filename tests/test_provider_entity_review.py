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

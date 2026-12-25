from datetime import datetime, timezone

from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
from omegaplus_engine.data.provider_entity_review import approve_provider_entity_candidate
from omegaplus_engine.data.api_football_identity_resolution import resolve_api_football_fixture_identity
from omegaplus_engine.data.api_football_identity import record_api_football_fixture_candidates


NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
FIXTURE = {
    "fixture": {"id": 1001},
    "league": {"id": 39, "name": "Premier League"},
    "teams": {
        "home": {"id": 42, "name": "Arsenal"},
        "away": {"id": 49, "name": "Chelsea"},
    },
}


def setup_stores():
    candidates, mappings = ProviderEntityCandidateStore(), EntityMappingStore()
    record_api_football_fixture_candidates(FIXTURE, candidates, observed_at_utc=NOW)
    return candidates, mappings


def review(candidates, mappings, entity_type, external_id, canonical_id):
    reference = next(
        row for row in candidates.candidates_for_scope(
            provider_id="api-football", sport_id="football",
            provider_namespace="api-football-v3",
        )
        if row["entity_type"] == entity_type and row["external_id"] == external_id
    )
    return approve_provider_entity_candidate(
        candidates, mappings, reference["candidate_id"],
        canonical_id=canonical_id, reviewer_id="reviewer-1",
        reviewed_at_utc=NOW, review_evidence_reference="review-evidence:fixture-1001",
    )


def test_fixture_is_not_canonical_identity_eligible_until_all_three_mappings_verified():
    candidates, mappings = setup_stores()
    review(candidates, mappings, "competition", "39", "england-premier-league")
    review(candidates, mappings, "participant", "42", "arsenal")
    result = resolve_api_football_fixture_identity(FIXTURE, candidates, mappings)
    assert result["status"] == "unresolved"
    assert result["canonical_identity_eligible"] is False
    assert result["unresolved"][0]["provider_id"] == "49"


def test_fully_reviewed_fixture_resolves_exact_provider_ids():
    candidates, mappings = setup_stores()
    review(candidates, mappings, "competition", "39", "england-premier-league")
    review(candidates, mappings, "participant", "42", "arsenal")
    review(candidates, mappings, "participant", "49", "chelsea")
    result = resolve_api_football_fixture_identity(FIXTURE, candidates, mappings)
    assert result["status"] == "fully_resolved"
    assert result["canonical_identity_eligible"] is True
    assert result["resolved"]["competition"]["canonical_key"] == "football:competition:england-premier-league"
    assert result["resolved"]["participant:42"]["canonical_key"] == "football:participant:arsenal"
    assert result["resolved"]["participant:49"]["canonical_key"] == "football:participant:chelsea"


def test_missing_candidate_is_unresolved_not_inferred_from_label():
    candidates, mappings = ProviderEntityCandidateStore(), EntityMappingStore()
    result = resolve_api_football_fixture_identity(FIXTURE, candidates, mappings)
    assert result["status"] == "unresolved"
    assert result["canonical_identity_eligible"] is False
    assert len(result["unresolved"]) == 3
    assert all(item["reason"] == "candidate_not_recorded" for item in result["unresolved"])

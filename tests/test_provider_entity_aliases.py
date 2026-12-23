from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
from omegaplus_engine.data.provider_entity_review import approve_provider_entity_candidate
from omegaplus_engine.data.provider_entity_aliases import build_verified_provider_name_mappings
from omegaplus_engine.sports.identity import ProviderEntityReference


NOW = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)


def record_candidate(store, entity_type, external_id, label):
    reference = ProviderEntityReference(
        "api-football", "football", entity_type, external_id, "api-football-v3"
    )
    return store.record(
        reference, display_name=label, source_fixture_id="api-football:fixture:1",
        evidence_reference="api-football:fixture:1", observed_at_utc=NOW,
    )


def approve(candidates, mappings, candidate_id, canonical_id):
    return approve_provider_entity_candidate(
        candidates, mappings, candidate_id, canonical_id=canonical_id,
        reviewer_id="reviewer-1", reviewed_at_utc=NOW,
        review_evidence_reference="review-evidence:1",
    )


def test_only_verified_provider_entities_become_name_aliases():
    candidates, mappings = ProviderEntityCandidateStore(), EntityMappingStore()
    unreviewed = record_candidate(candidates, "participant", "42", "Arsenal")
    verified = record_candidate(candidates, "participant", "43", "Chelsea")
    approve(candidates, mappings, verified["candidate_id"], "chelsea")
    teams, competitions = build_verified_provider_name_mappings(
        candidates, mappings, provider_id="api-football"
    )
    assert teams.resolve("Chelsea", provider="api-football") == "chelsea"
    assert teams.resolve("Arsenal", provider="api-football") == "Arsenal"
    assert competitions.resolve("Premier League", provider="api-football") == "Premier League"


def test_verified_competition_and_team_aliases_are_separately_scoped():
    candidates, mappings = ProviderEntityCandidateStore(), EntityMappingStore()
    team = record_candidate(candidates, "participant", "42", "Arsenal")
    league = record_candidate(candidates, "competition", "39", "Premier League")
    approve(candidates, mappings, team["candidate_id"], "arsenal")
    approve(candidates, mappings, league["candidate_id"], "england-premier-league")
    teams, competitions = build_verified_provider_name_mappings(
        candidates, mappings, provider_id="api-football"
    )
    assert teams.resolve("Arsenal", provider="api-football") == "arsenal"
    assert competitions.resolve("Premier League", provider="api-football") == "england-premier-league"


def test_conflicting_verified_label_alias_fails_closed():
    candidates, mappings = ProviderEntityCandidateStore(), EntityMappingStore()
    first = record_candidate(candidates, "participant", "42", "United FC")
    second = record_candidate(candidates, "participant", "43", "United-FC")
    approve(candidates, mappings, first["candidate_id"], "united-a")
    approve(candidates, mappings, second["candidate_id"], "united-b")
    with pytest.raises(ValueError, match="label collision"):
        build_verified_provider_name_mappings(
            candidates, mappings, provider_id="api-football"
        )


def test_alias_builder_rejects_provider_scope_leakage():
    candidates, mappings = ProviderEntityCandidateStore(), EntityMappingStore()
    row = record_candidate(candidates, "participant", "42", "Arsenal")
    approve(candidates, mappings, row["candidate_id"], "arsenal")
    teams, _ = build_verified_provider_name_mappings(
        candidates, mappings, provider_id="different-provider"
    )
    assert teams.resolve("Arsenal", provider="different-provider") == "Arsenal"

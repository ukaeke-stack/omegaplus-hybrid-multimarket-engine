from omegaplus_engine.data.api_football_identity import (
    stage_api_football_fixture_identity_candidates,
)
from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.sports.identity import ProviderEntityReference


def fixture():
    return {
        "league": {"id": 39, "name": "Premier League", "country": "England"},
        "teams": {
            "home": {"id": 42, "name": "Arsenal"},
            "away": {"id": 49, "name": "Chelsea"},
        },
    }


def test_unmapped_provider_entities_are_reported_not_guessed():
    store = EntityMappingStore()
    result = stage_api_football_fixture_identity_candidates(fixture(), store)
    assert result["staged_count"] == 0
    assert result["unresolved_count"] == 3
    assert result["auto_verified"] == 0
    ref = ProviderEntityReference("api-football", "football", "participant", "42", "api-football-v3")
    assert store.verified_mapping(ref) is None


def test_explicit_canonical_candidates_are_quarantined_not_verified():
    store = EntityMappingStore()
    result = stage_api_football_fixture_identity_candidates(
        fixture(), store,
        canonical_ids={
            ("competition", "39"): "england-premier-league",
            ("participant", "42"): "arsenal",
        },
    )
    assert result["staged_count"] == 2
    assert result["unresolved_count"] == 1
    assert result["auto_verified"] == 0
    ref = ProviderEntityReference("api-football", "football", "participant", "42", "api-football-v3")
    assert store.verified_mapping(ref) is None
    assert [row["status"] for row in store.decisions_for_provider(ref)] == ["quarantined"]


def test_provider_ids_are_sport_and_entity_scoped():
    store = EntityMappingStore()
    result = stage_api_football_fixture_identity_candidates(
        fixture(), store,
        canonical_ids={("participant", "42"): "arsenal"},
    )
    assert result["staged_count"] == 1
    assert result["staged"][0]["canonical_key"] == "football:participant:arsenal"


def test_invalid_or_duplicate_provider_ids_fail_closed():
    store = EntityMappingStore()
    bad = fixture()
    bad["teams"]["home"]["id"] = True
    try:
        stage_api_football_fixture_identity_candidates(bad, store)
    except ValueError as exc:
        assert "positive provider integer ID" in str(exc)
    else:
        raise AssertionError("boolean provider ID must be rejected")

    duplicate = fixture()
    duplicate["teams"]["away"]["id"] = duplicate["teams"]["home"]["id"]
    try:
        stage_api_football_fixture_identity_candidates(duplicate, store)
    except ValueError as exc:
        assert "duplicate provider entity identity" in str(exc)
    else:
        raise AssertionError("duplicate provider entity identity must be rejected")

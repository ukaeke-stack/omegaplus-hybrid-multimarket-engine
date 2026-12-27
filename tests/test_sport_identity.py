import pytest

from omegaplus_engine.sports.identity import (
    CanonicalEntityIdentity,
    EntityMapping,
    ProviderEntityReference,
)


def test_canonical_identity_is_sport_scoped():
    football = CanonicalEntityIdentity("football", "participant", "club-42")
    basketball = CanonicalEntityIdentity("basketball", "participant", "club-42")
    assert football.key != basketball.key


def test_provider_reference_scope_prevents_cross_sport_collision():
    football = ProviderEntityReference("provider-x", "football", "event", "991")
    basketball = ProviderEntityReference("provider-x", "basketball", "event", "991")
    assert football.key != basketball.key


def test_namespace_is_part_of_provider_identity():
    first = ProviderEntityReference("provider-x", "football", "event", "991", "men")
    second = ProviderEntityReference("provider-x", "football", "event", "991", "women")
    assert first.key != second.key


def test_mapping_requires_matching_sport_and_entity_type():
    reference = ProviderEntityReference("provider-x", "football", "event", "991")
    wrong_sport = CanonicalEntityIdentity("basketball", "event", "event-1")
    with pytest.raises(ValueError, match="share sport and entity type"):
        EntityMapping(reference, wrong_sport, "v1")


def test_mapping_requires_matching_entity_type():
    reference = ProviderEntityReference("provider-x", "football", "event", "991")
    participant = CanonicalEntityIdentity("football", "participant", "team-1")
    with pytest.raises(ValueError, match="share sport and entity type"):
        EntityMapping(reference, participant, "v1")


def test_mapping_key_contains_provider_and_canonical_provenance():
    reference = ProviderEntityReference("provider-x", "football", "event", "991", "men")
    identity = CanonicalEntityIdentity("football", "event", "fixture-1")
    mapping = EntityMapping(reference, identity, "v2")
    assert "provider-x:football:event:men:991" in mapping.key
    assert "football:event:fixture-1@v2" in mapping.key


@pytest.mark.parametrize("value", ["", " ", "not valid", "bad/value", "x" * 129])
def test_external_identifiers_reject_unsafe_or_unstable_values(value):
    with pytest.raises(ValueError):
        ProviderEntityReference("provider-x", "football", "event", value)


def test_unknown_sport_is_rejected():
    with pytest.raises(KeyError, match="Unknown sport_id"):
        CanonicalEntityIdentity("rugby", "event", "e-1")


def test_unknown_entity_type_is_rejected():
    with pytest.raises(ValueError, match="unsupported entity_type"):
        CanonicalEntityIdentity("football", "player-stat", "p-1")

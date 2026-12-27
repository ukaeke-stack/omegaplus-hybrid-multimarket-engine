"""Resolve API-Football fixture identities only through reviewed mappings."""
from __future__ import annotations

from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
from omegaplus_engine.sports.identity import ProviderEntityReference

from omegaplus_engine.data.api_football_identity import (
    PROVIDER_ID, PROVIDER_NAMESPACE, SPORT_ID, _provider_id,
)


def resolve_api_football_fixture_identity(
    fixture: dict,
    candidate_store: ProviderEntityCandidateStore,
    mapping_store: EntityMappingStore,
) -> dict[str, object]:
    """Return canonical IDs for one fixture, or an explicit unresolved result.

    This does not alter raw observations. Missing or unreviewed mappings are
    returned as unresolved; callers must not promote the fixture into a
    canonical identity dataset unless status is fully_resolved.
    """
    if not isinstance(candidate_store, ProviderEntityCandidateStore):
        raise TypeError("candidate_store must be a ProviderEntityCandidateStore")
    if not isinstance(mapping_store, EntityMappingStore):
        raise TypeError("mapping_store must be an EntityMappingStore")
    try:
        fixture_id = _provider_id(fixture["fixture"]["id"], "fixture_id")
        league = fixture["league"]
        teams = fixture["teams"]
        entities = (
            ("competition", league["id"], league["name"]),
            ("participant", teams["home"]["id"], teams["home"]["name"]),
            ("participant", teams["away"]["id"], teams["away"]["name"]),
        )
    except (KeyError, TypeError) as exc:
        raise ValueError("fixture is missing provider entity identity fields") from exc

    resolved: dict[str, dict[str, str]] = {}
    unresolved: list[dict[str, str]] = []
    for entity_type, raw_id, raw_name in entities:
        external_id = _provider_id(raw_id, f"{entity_type}_id")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ValueError(f"{entity_type} name must be non-empty")
        reference = ProviderEntityReference(
            provider_id=PROVIDER_ID, sport_id=SPORT_ID,
            entity_type=entity_type, external_id=external_id,
            provider_namespace=PROVIDER_NAMESPACE,
        )
        observations = candidate_store.candidates_for_provider(reference)
        if not observations:
            unresolved.append({
                "entity_type": entity_type, "provider_id": external_id,
                "label": raw_name.strip(), "reason": "candidate_not_recorded",
            })
            continue
        canonical_key = mapping_store.verified_mapping(reference)
        if canonical_key is None:
            unresolved.append({
                "entity_type": entity_type, "provider_id": external_id,
                "label": raw_name.strip(), "reason": "mapping_not_verified",
            })
            continue
        expected_prefix = f"{SPORT_ID}:{entity_type}:"
        if not canonical_key.startswith(expected_prefix):
            raise ValueError("verified mapping violates sport/entity scope")
        resolved[entity_type if entity_type == "competition" else f"{entity_type}:{external_id}"] = {
            "provider_id": external_id,
            "provider_label": raw_name.strip(),
            "canonical_key": canonical_key,
        }

    complete = not unresolved and len(resolved) == 3
    return {
        "fixture_id": f"api-football:{fixture_id}",
        "status": "fully_resolved" if complete else "unresolved",
        "canonical_identity_eligible": complete,
        "resolved": resolved,
        "unresolved": unresolved,
    }

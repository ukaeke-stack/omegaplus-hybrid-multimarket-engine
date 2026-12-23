"""Stage API-Football entity identity candidates without auto-verifying them.

Provider IDs are scoped to API-Football, football and entity type. Canonical
IDs must be supplied by an explicit review/import process; names are never
silently promoted to canonical identities.
"""
from __future__ import annotations

from collections.abc import Mapping

from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.sports.identity import (
    CanonicalEntityIdentity,
    EntityMapping,
    ProviderEntityReference,
)

PROVIDER_ID = "api-football"
PROVIDER_NAMESPACE = "api-football-v3"
SPORT_ID = "football"
MAPPING_VERSION = "api-football-v3-candidate-v1"


def _provider_id(value: object, field: str) -> str:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{field} must be a positive provider integer ID")
    return str(value)


def stage_api_football_fixture_identity_candidates(
    fixture: dict,
    mapping_store: EntityMappingStore,
    *,
    canonical_ids: Mapping[tuple[str, str], str] | None = None,
) -> dict[str, object]:
    """Append candidate mappings as quarantined; never auto-verify provider IDs.

    `canonical_ids` is an explicit mapping from (entity_type, provider ID) to
    an already-established canonical ID. Missing entries are returned as
    unresolved and are not guessed from display names.
    """
    if not isinstance(fixture, dict):
        raise ValueError("fixture must be an object")
    if not isinstance(mapping_store, EntityMappingStore):
        raise TypeError("mapping_store must be an EntityMappingStore")
    if canonical_ids is not None and not isinstance(canonical_ids, Mapping):
        raise TypeError("canonical_ids must be a mapping when supplied")
    try:
        league = fixture["league"]
        teams = fixture["teams"]
        home = teams["home"]
        away = teams["away"]
        entities = (
            ("competition", league["id"], league["name"]),
            ("participant", home["id"], home["name"]),
            ("participant", away["id"], away["name"]),
        )
    except (KeyError, TypeError) as exc:
        raise ValueError("fixture is missing API-Football league/team identity fields") from exc

    normalized: list[tuple[str, str, str]] = []
    seen: set[tuple[str, str]] = set()
    for entity_type, raw_id, raw_name in entities:
        external_id = _provider_id(raw_id, f"{entity_type}_id")
        if not isinstance(raw_name, str) or not raw_name.strip():
            raise ValueError(f"{entity_type} name must be non-empty")
        key = (entity_type, external_id)
        if key in seen:
            raise ValueError("fixture contains duplicate provider entity identity")
        seen.add(key)
        normalized.append((entity_type, external_id, raw_name.strip()))

    staged: list[dict[str, object]] = []
    unresolved: list[dict[str, str]] = []
    for entity_type, external_id, label in normalized:
        canonical_id = canonical_ids.get((entity_type, external_id)) if canonical_ids else None
        if canonical_id is None:
            unresolved.append({"entity_type": entity_type, "provider_id": external_id, "label": label})
            continue
        reference = ProviderEntityReference(
            provider_id=PROVIDER_ID,
            sport_id=SPORT_ID,
            entity_type=entity_type,
            provider_namespace=PROVIDER_NAMESPACE,
            external_id=external_id,
        )
        identity = CanonicalEntityIdentity(
            sport_id=SPORT_ID, entity_type=entity_type, canonical_id=canonical_id
        )
        decision = mapping_store.record(
            EntityMapping(reference, identity, MAPPING_VERSION), status="quarantined",
            evidence_reference=f"api-football:fixture-entity:{external_id}",
        )
        staged.append({
            "entity_type": entity_type,
            "provider_id": external_id,
            "label": label,
            "canonical_key": identity.key,
            "decision": decision,
        })
    return {
        "status": "candidates_staged" if staged else "unresolved",
        "staged_count": len(staged),
        "unresolved_count": len(unresolved),
        "staged": staged,
        "unresolved": unresolved,
        "auto_verified": 0,
    }

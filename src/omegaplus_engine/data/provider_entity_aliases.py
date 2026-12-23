"""Build conservative name aliases from reviewed provider entity identities.

Only candidate observations whose exact provider reference has an active
verified mapping are eligible. Conflicting labels fail closed rather than
being silently assigned to one canonical entity.
"""
from __future__ import annotations

from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
from omegaplus_engine.data.competition_mapping import CompetitionMapping
from omegaplus_engine.data.team_mapping import TeamMapping
from omegaplus_engine.sports.identity import ProviderEntityReference


def build_verified_provider_name_mappings(
    candidate_store: ProviderEntityCandidateStore,
    mapping_store: EntityMappingStore,
    *,
    provider_id: str,
    sport_id: str = "football",
    provider_namespace: str = "api-football-v3",
) -> tuple[TeamMapping, CompetitionMapping]:
    """Return name aliases backed by explicit verified canonical decisions.

    Candidate labels are never used as canonical IDs. Every alias is scoped
    to the provider and competition label observed with it. A single normalized
    label resolving to multiple canonical IDs raises, leaving reconciliation
    unavailable until a reviewer resolves the collision.
    """
    if not isinstance(candidate_store, ProviderEntityCandidateStore):
        raise TypeError("candidate_store must be a ProviderEntityCandidateStore")
    if not isinstance(mapping_store, EntityMappingStore):
        raise TypeError("mapping_store must be an EntityMappingStore")
    for field, value in (("provider_id", provider_id), ("sport_id", sport_id),
                         ("provider_namespace", provider_namespace)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be non-empty")

    teams = TeamMapping()
    competitions = CompetitionMapping()
    # Candidate rows are append-only; fetch the provider-specific snapshot and
    # deduplicate identical display aliases only after canonical verification.
    with candidate_store._lock:
        rows = candidate_store._db.execute(
            """SELECT * FROM provider_entity_candidates
               WHERE provider_id=? AND sport_id=? AND provider_namespace=?
               ORDER BY candidate_id""",
            (provider_id.strip(), sport_id.strip(), provider_namespace.strip()),
        ).fetchall()

    verified_aliases: dict[tuple[str, str], str] = {}
    for row in rows:
        reference = ProviderEntityReference(
            provider_id=str(row["provider_id"]),
            sport_id=str(row["sport_id"]),
            entity_type=str(row["entity_type"]),
            external_id=str(row["external_id"]),
            provider_namespace=str(row["provider_namespace"]),
        )
        canonical_key = mapping_store.verified_mapping(reference)
        if canonical_key is None:
            continue
        canonical_prefix = f"{sport_id.strip()}:{reference.entity_type}:"
        if not canonical_key.startswith(canonical_prefix):
            raise ValueError("verified mapping has an unexpected sport/entity scope")
        canonical_id = canonical_key[len(canonical_prefix):]
        alias = str(row["display_name"])
        alias_key = (reference.entity_type, "".join(ch for ch in alias.casefold() if ch.isalnum()))
        existing = verified_aliases.get(alias_key)
        if existing is not None and existing != canonical_id:
            raise ValueError(
                f"verified provider label collision for {alias!r}; "
                "manual alias disambiguation is required"
            )
        verified_aliases[alias_key] = canonical_id
        if reference.entity_type == "participant":
            teams.add(alias, canonical_id, provider=provider_id.strip())
        elif reference.entity_type == "competition":
            competitions.add(alias, canonical_id, provider=provider_id.strip())
    return teams, competitions

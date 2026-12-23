"""Build conservative aliases from reviewed provider entity identities.

Participant aliases are scoped to the canonical competition observed in the
same fixture whenever that competition has a verified mapping. Labels are
never used as canonical IDs; unresolved competition context cannot be guessed.
"""
from __future__ import annotations

from omegaplus_engine.data.entity_mapping_store import EntityMappingStore
from omegaplus_engine.data.provider_entity_candidate_store import ProviderEntityCandidateStore
from omegaplus_engine.data.competition_mapping import CompetitionMapping
from omegaplus_engine.data.team_mapping import TeamMapping
from omegaplus_engine.sports.identity import ProviderEntityReference


def _reference(row: dict[str, object]) -> ProviderEntityReference:
    return ProviderEntityReference(
        provider_id=str(row["provider_id"]),
        sport_id=str(row["sport_id"]),
        entity_type=str(row["entity_type"]),
        external_id=str(row["external_id"]),
        provider_namespace=str(row["provider_namespace"]),
    )


def build_verified_provider_name_mappings(
    candidate_store: ProviderEntityCandidateStore,
    mapping_store: EntityMappingStore,
    *,
    provider_id: str,
    sport_id: str = "football",
    provider_namespace: str = "api-football-v3",
) -> tuple[TeamMapping, CompetitionMapping]:
    """Return aliases backed by verified mappings and fixture-linked context.

    Teams observed in fixtures with a verified competition mapping receive a
    competition-scoped alias. If that fixture's competition is not verified,
    the team alias remains provider-scoped and collisions fail closed.
    """
    if not isinstance(candidate_store, ProviderEntityCandidateStore):
        raise TypeError("candidate_store must be a ProviderEntityCandidateStore")
    if not isinstance(mapping_store, EntityMappingStore):
        raise TypeError("mapping_store must be an EntityMappingStore")
    for field, value in (("provider_id", provider_id), ("sport_id", sport_id),
                         ("provider_namespace", provider_namespace)):
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field} must be non-empty")

    provider_id = provider_id.strip()
    sport_id = sport_id.strip()
    provider_namespace = provider_namespace.strip()
    teams = TeamMapping()
    competitions = CompetitionMapping()
    rows = candidate_store.candidates_for_scope(
        provider_id=provider_id, sport_id=sport_id,
        provider_namespace=provider_namespace,
    )

    verified_by_fixture: dict[tuple[str, str], dict[str, str]] = {}
    verified_rows: list[tuple[dict[str, object], str]] = []
    for row in rows:
        reference = _reference(row)
        canonical_key = mapping_store.verified_mapping(reference)
        if canonical_key is None:
            continue
        prefix = f"{sport_id}:{reference.entity_type}:"
        if not canonical_key.startswith(prefix):
            raise ValueError("verified mapping has an unexpected sport/entity scope")
        canonical_id = canonical_key[len(prefix):]
        verified_rows.append((row, canonical_id))
        if reference.entity_type == "competition":
            verified_by_fixture[(str(row["source_fixture_id"]), reference.entity_type)] = {
                "canonical_id": canonical_id,
                "label": str(row["display_name"]),
            }

    # A normalized label may safely map to different clubs in different
    # competitions; same-scope disagreement remains a hard error in TeamMapping.
    competition_alias_targets: dict[str, set[str]] = {}
    competition_alias_labels: dict[str, str] = {}
    for row, canonical_id in verified_rows:
        reference = _reference(row)
        if reference.entity_type == "competition":
            normalized = "".join(ch for ch in str(row["display_name"]).casefold() if ch.isalnum())
            competition_alias_targets.setdefault(normalized, set()).add(canonical_id)
            competition_alias_labels[normalized] = str(row["display_name"])

    # Competition labels are provider-scoped, not region-scoped. If one label
    # maps to multiple canonical competitions, omit that ambiguous alias rather
    # than allowing it to poison all fixture-specific team resolution.
    for normalized, targets in competition_alias_targets.items():
        if len(targets) == 1:
            competitions.add(
                competition_alias_labels[normalized], next(iter(targets)),
                provider=provider_id,
            )

    for row, canonical_id in verified_rows:
        reference = _reference(row)
        if reference.entity_type != "participant":
            continue
        alias = str(row["display_name"])
        competition = verified_by_fixture.get(
            (str(row["source_fixture_id"]), "competition")
        )
        teams.add(
            alias, canonical_id, provider=provider_id,
            competition=competition["canonical_id"] if competition else None,
        )
    return teams, competitions

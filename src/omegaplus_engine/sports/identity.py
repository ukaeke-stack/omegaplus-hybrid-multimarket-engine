"""Sport-scoped canonical and provider identity contracts.

External identifiers are never globally unique by assumption: provider, sport,
entity type and provider namespace jointly define their identity boundary.
"""
from __future__ import annotations

from dataclasses import dataclass
import re

from omegaplus_engine.sports.catalog import get_sport

_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_ENTITY_TYPES = frozenset({"event", "competition", "participant", "season", "venue"})


def _required_identifier(value: str, field: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value.strip()):
        raise ValueError(f"{field} must be a non-empty stable identifier")
    return value.strip()


@dataclass(frozen=True, slots=True)
class CanonicalEntityIdentity:
    """Canonical entity key; its sport scope is part of the identity."""

    sport_id: str
    entity_type: str
    canonical_id: str

    def __post_init__(self) -> None:
        get_sport(self.sport_id)
        if self.entity_type not in _ENTITY_TYPES:
            raise ValueError(f"unsupported entity_type: {self.entity_type!r}")
        object.__setattr__(self, "canonical_id", _required_identifier(self.canonical_id, "canonical_id"))

    @property
    def key(self) -> str:
        return f"{self.sport_id}:{self.entity_type}:{self.canonical_id}"


@dataclass(frozen=True, slots=True)
class ProviderEntityReference:
    """Provider-side identifier explicitly mapped to one sport-scoped entity."""

    provider_id: str
    sport_id: str
    entity_type: str
    external_id: str
    provider_namespace: str = "default"

    def __post_init__(self) -> None:
        get_sport(self.sport_id)
        if self.entity_type not in _ENTITY_TYPES:
            raise ValueError(f"unsupported entity_type: {self.entity_type!r}")
        for field in ("provider_id", "external_id", "provider_namespace"):
            object.__setattr__(self, field, _required_identifier(getattr(self, field), field))

    @property
    def key(self) -> str:
        return ":".join((self.provider_id, self.sport_id, self.entity_type,
                         self.provider_namespace, self.external_id))

    def maps_to(self, identity: CanonicalEntityIdentity) -> bool:
        if not isinstance(identity, CanonicalEntityIdentity):
            raise TypeError("identity must be a CanonicalEntityIdentity")
        return self.sport_id == identity.sport_id and self.entity_type == identity.entity_type


@dataclass(frozen=True, slots=True)
class EntityMapping:
    """Auditable association between one provider reference and one canonical key."""

    provider_reference: ProviderEntityReference
    canonical_identity: CanonicalEntityIdentity
    mapping_version: str

    def __post_init__(self) -> None:
        if not self.provider_reference.maps_to(self.canonical_identity):
            raise ValueError("provider and canonical identities must share sport and entity type")
        object.__setattr__(self, "mapping_version", _required_identifier(self.mapping_version, "mapping_version"))

    @property
    def key(self) -> str:
        return f"{self.provider_reference.key}=>{self.canonical_identity.key}@{self.mapping_version}"

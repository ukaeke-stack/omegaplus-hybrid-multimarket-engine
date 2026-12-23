"""Sport-neutral global competition identity and evidence-gated coverage registry.

The registry separates canonical competition identity from provider identifiers.
Registration and discovery never imply fixture access, model readiness, or public
prediction eligibility.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import re
from typing import Iterable

from omegaplus_engine.sports.catalog import get_sport

_COMPETITION_ID = re.compile(r"^[a-z0-9][a-z0-9._:-]{1,127}$")
_COUNTRY_CODE = re.compile(r"^[A-Z]{2}$")
_GENDERS = frozenset({"men", "women", "mixed", "open"})
_AGE_GROUPS = frozenset({"senior", "youth", "reserve", "other"})
_SCOPES = frozenset({"domestic", "international"})


@dataclass(frozen=True, slots=True)
class ProviderCompetitionReference:
    """A provider's identifier for one canonical competition."""

    provider: str
    provider_competition_id: str
    retrieved_at_utc: datetime

    def __post_init__(self) -> None:
        if not self.provider.strip() or not self.provider_competition_id.strip():
            raise ValueError("provider and provider_competition_id must be non-empty")
        if self.retrieved_at_utc.tzinfo is None or self.retrieved_at_utc.utcoffset() is None:
            raise ValueError("retrieved_at_utc must be timezone-aware")


@dataclass(frozen=True, slots=True)
class CompetitionCoverageEvidence:
    """Evidence gates for progressive coverage; booleans alone never prove rights."""

    provider_references: tuple[ProviderCompetitionReference, ...] = ()
    fixtures_available: bool = False
    results_available: bool = False
    kickoff_timestamps_verified: bool = False
    result_availability_timestamps_verified: bool = False
    rights_review_reference: str | None = None
    chronological_validation_reference: str | None = None
    validated_market_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        for name in (
            "fixtures_available",
            "results_available",
            "kickoff_timestamps_verified",
            "result_availability_timestamps_verified",
        ):
            if not isinstance(getattr(self, name), bool):
                raise ValueError(f"{name} must be a boolean")
        if self.rights_review_reference is not None and not self.rights_review_reference.strip():
            raise ValueError("rights_review_reference must be non-empty when supplied")
        if self.chronological_validation_reference is not None and not self.chronological_validation_reference.strip():
            raise ValueError("chronological_validation_reference must be non-empty when supplied")
        if len(set(self.validated_market_ids)) != len(self.validated_market_ids):
            raise ValueError("validated_market_ids must be unique")
        if any(not market_id.strip() for market_id in self.validated_market_ids):
            raise ValueError("validated_market_ids must contain non-empty identifiers")
        if self.validated_market_ids and not self.chronological_validation_reference:
            raise ValueError("market validation requires a chronological validation reference")

    @property
    def level(self) -> str:
        """Return the highest evidence level reached, never an inferred quality score."""
        if not self.provider_references:
            return "registered"
        if not (self.fixtures_available and self.results_available):
            return "discovered"
        if not (
            self.kickoff_timestamps_verified
            and self.result_availability_timestamps_verified
            and self.rights_review_reference
        ):
            return "tracked"
        if not self.chronological_validation_reference:
            return "integrated"
        return "research_eligible"


@dataclass(frozen=True, slots=True)
class CompetitionIdentity:
    """Canonical competition identity, independent of provider naming/IDs."""

    competition_id: str
    sport_id: str
    name: str
    competition_type: str
    scope: str
    country_code: str | None = None
    country_name: str | None = None
    region: str | None = None
    gender: str = "men"
    age_group: str = "senior"
    provider_references: tuple[ProviderCompetitionReference, ...] = ()
    coverage: CompetitionCoverageEvidence = CompetitionCoverageEvidence()

    def __post_init__(self) -> None:
        if not _COMPETITION_ID.fullmatch(self.competition_id):
            raise ValueError("competition_id must be a stable lowercase canonical identifier")
        get_sport(self.sport_id)
        for field_name in ("name", "competition_type"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field_name} must be non-empty")
        if self.scope not in _SCOPES:
            raise ValueError("scope must be domestic or international")
        if self.scope == "domestic":
            if not self.country_code or not _COUNTRY_CODE.fullmatch(self.country_code):
                raise ValueError("domestic competitions require an uppercase ISO alpha-2 country_code")
            if not self.country_name or not self.country_name.strip():
                raise ValueError("domestic competitions require country_name")
        elif self.country_code is not None:
            raise ValueError("international competitions must not claim a single country_code")
        if self.region is not None and not self.region.strip():
            raise ValueError("region must be non-empty when supplied")
        if self.scope == "international" and not self.region:
            raise ValueError("international competitions require a region or governing area")
        if self.gender not in _GENDERS:
            raise ValueError("gender must be men, women, mixed, or open")
        if self.age_group not in _AGE_GROUPS:
            raise ValueError("age_group must be senior, youth, reserve, or other")
        if len(set(self.provider_references)) != len(self.provider_references):
            raise ValueError("provider_references must be unique")
        if self.coverage.provider_references != self.provider_references:
            raise ValueError("coverage provider references must match competition provider references")

    @property
    def identity(self) -> tuple[str, str]:
        """Sport-scoped identity; provider IDs and display names are not canonical keys."""
        return self.sport_id, self.competition_id

    @property
    def coverage_level(self) -> str:
        return self.coverage.level


class GlobalCompetitionRegistry:
    """In-memory canonical registry with collision-safe provider crosswalks.

    Persistence is deliberately delegated to the platform's durable data layer;
    this class defines and validates the domain contract.
    """

    def __init__(self, competitions: Iterable[CompetitionIdentity] = ()) -> None:
        self._competitions: dict[tuple[str, str], CompetitionIdentity] = {}
        self._provider_index: dict[tuple[str, str, str], tuple[str, str]] = {}
        for competition in competitions:
            self.register(competition)

    def register(self, competition: CompetitionIdentity) -> None:
        identity = competition.identity
        if identity in self._competitions:
            raise ValueError(f"competition already registered: {identity!r}")
        pending_keys = [
            (competition.sport_id, reference.provider, reference.provider_competition_id)
            for reference in competition.provider_references
        ]
        if len(set(pending_keys)) != len(pending_keys):
            raise ValueError("provider references collide within this competition")
        for key in pending_keys:
            existing = self._provider_index.get(key)
            if existing is not None and existing != identity:
                raise ValueError(f"provider competition ID already mapped: {key!r}")
        self._competitions[identity] = competition
        for key in pending_keys:
            self._provider_index[key] = identity

    def get(self, sport_id: str, competition_id: str) -> CompetitionIdentity:
        try:
            return self._competitions[(sport_id, competition_id)]
        except KeyError as exc:
            raise KeyError(f"unknown competition identity: {(sport_id, competition_id)!r}") from exc

    def get_by_provider(
        self, sport_id: str, provider: str, provider_competition_id: str
    ) -> CompetitionIdentity:
        key = (sport_id, provider, provider_competition_id)
        try:
            identity = self._provider_index[key]
        except KeyError as exc:
            raise KeyError(f"unknown provider competition reference: {key!r}") from exc
        return self._competitions[identity]

    def list(
        self, *, sport_id: str | None = None, coverage_level: str | None = None
    ) -> tuple[CompetitionIdentity, ...]:
        if sport_id is not None:
            get_sport(sport_id)
        levels = {"registered", "discovered", "tracked", "integrated", "research_eligible"}
        if coverage_level is not None and coverage_level not in levels:
            raise ValueError(f"coverage_level must be one of {sorted(levels)}")
        return tuple(
            item for item in self._competitions.values()
            if (sport_id is None or item.sport_id == sport_id)
            and (coverage_level is None or item.coverage_level == coverage_level)
        )

    def market_research_eligible(
        self, sport_id: str, competition_id: str, market_id: str
    ) -> bool:
        """Require both competition evidence and the central sport-market contract."""
        from omegaplus_engine.markets.compatibility import require_research_eligible_market

        competition = self.get(sport_id, competition_id)
        if competition.coverage_level != "research_eligible":
            return False
        if market_id not in competition.coverage.validated_market_ids:
            return False
        try:
            require_research_eligible_market(sport_id, market_id)
        except (KeyError, ValueError):
            return False
        return True

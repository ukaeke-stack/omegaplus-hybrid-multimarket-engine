"""Normalize authenticated provider result snapshots into canonical records.

Fixture identity is supplied by an independently reviewed fixture registry;
provider-supplied names, competition labels, and kickoff timestamps are never
trusted to establish canonical fixture identity.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from typing import Any, Mapping

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_evidence_store import StoredResultEvidence


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("stored provider payload contains duplicate JSON keys")
        result[key] = value
    return result


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class CanonicalFixtureIdentity:
    """Reviewed mapping from one provider fixture identifier to canonical fixture."""

    provider_fixture_id: str
    match_id: str
    kickoff_utc: datetime
    competition: str
    home_team: str
    away_team: str

    def __post_init__(self) -> None:
        for name in ("provider_fixture_id", "match_id", "competition", "home_team", "away_team"):
            value = getattr(self, name)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{name} must be a non-empty string")
        if self.home_team.strip().casefold() == self.away_team.strip().casefold():
            raise ValueError("home_team and away_team must be different")
        object.__setattr__(self, "kickoff_utc", _utc(self.kickoff_utc, "kickoff_utc"))


@dataclass(frozen=True, slots=True)
class ProviderResultFieldMap:
    """Explicit provider schema keys; no fuzzy or guessed field matching."""

    fixture_id: str = "fixture_id"
    status: str = "status"
    home_score: str = "home_score"
    away_score: str = "away_score"

    def __post_init__(self) -> None:
        values = (self.fixture_id, self.status, self.home_score, self.away_score)
        if any(not isinstance(value, str) or not value.strip() for value in values):
            raise ValueError("provider result field names must be non-empty strings")
        if len(set(values)) != len(values):
            raise ValueError("provider result field names must be distinct")


def _score(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"provider {field} must be a non-negative integer")
    return value


class AuthenticatedResultNormalizer:
    """Convert stored authenticated payloads into canonical MatchRecord objects.

    The caller must supply a reviewed fixture map. The normalizer only accepts
    explicitly finished matches and exact provider field names. Its output
    retains the authenticated provider source ID so reconciliation can enforce
    an independent-source allowlist.
    """

    def __init__(
        self,
        fixture_map: Mapping[str, CanonicalFixtureIdentity],
        *,
        fields: ProviderResultFieldMap = ProviderResultFieldMap(),
        finished_status: str = "finished",
    ) -> None:
        if not isinstance(fixture_map, Mapping) or not fixture_map:
            raise ValueError("a reviewed provider fixture map is required")
        normalized: dict[str, CanonicalFixtureIdentity] = {}
        for provider_id, identity in fixture_map.items():
            if not isinstance(provider_id, str) or not provider_id.strip():
                raise ValueError("fixture map keys must be non-empty provider fixture IDs")
            if not isinstance(identity, CanonicalFixtureIdentity):
                raise ValueError("fixture map values must be CanonicalFixtureIdentity objects")
            if provider_id != identity.provider_fixture_id:
                raise ValueError("fixture map key must match identity.provider_fixture_id")
            normalized[provider_id] = identity
        if not isinstance(fields, ProviderResultFieldMap):
            raise ValueError("fields must be a ProviderResultFieldMap")
        if not isinstance(finished_status, str) or not finished_status.strip():
            raise ValueError("finished_status must be non-empty")
        self.fixture_map = dict(normalized)
        self.fields = fields
        self.finished_status = finished_status.strip().casefold()

    def normalize(self, evidence: StoredResultEvidence) -> MatchRecord:
        if not isinstance(evidence, StoredResultEvidence):
            raise ValueError("evidence must be loaded from the result evidence store")
        if not evidence.source_id.strip() or not evidence.key_id.strip():
            raise ValueError("stored evidence is missing provider provenance")
        verified_at = _utc(evidence.verified_at_utc, "verified_at_utc")
        try:
            payload = json.loads(
                evidence.raw_body.decode("utf-8"), object_pairs_hook=_unique_object
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("stored result evidence is not valid UTF-8 JSON") from exc
        if not isinstance(payload, dict):
            raise ValueError("stored result evidence must contain a JSON object")
        fixture_value = payload.get(self.fields.fixture_id)
        if not isinstance(fixture_value, str) or not fixture_value.strip():
            raise ValueError("provider payload is missing its fixture identifier")
        fixture_id = fixture_value.strip()
        identity = self.fixture_map.get(fixture_id)
        if identity is None:
            raise ValueError(f"provider fixture ID has no reviewed canonical mapping: {fixture_id}")
        status = payload.get(self.fields.status)
        if not isinstance(status, str) or status.strip().casefold() != self.finished_status:
            raise ValueError("provider fixture is not explicitly marked finished")
        home_goals = _score(payload.get(self.fields.home_score), self.fields.home_score)
        away_goals = _score(payload.get(self.fields.away_score), self.fields.away_score)
        if verified_at < identity.kickoff_utc:
            raise ValueError("authenticated result evidence predates canonical fixture kickoff")
        return MatchRecord(
            match_id=identity.match_id,
            kickoff_utc=identity.kickoff_utc,
            competition=identity.competition,
            home_team=identity.home_team,
            away_team=identity.away_team,
            home_goals=home_goals,
            away_goals=away_goals,
            source=evidence.source_id,
            retrieved_at_utc=verified_at,
        )

"""Detect cross-provider fixture/result disagreements without choosing a winner."""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any, Iterable, Mapping
from omegaplus_engine.data.observation_store import MatchObservation

FIXTURE_FIELDS = ("competition_id", "competition", "home_team_id", "home_team", "away_team_id", "away_team", "kickoff_utc", "status")
RESULT_FIELDS = ("status", "home_goals", "away_goals")

@dataclass(frozen=True, slots=True)
class ConflictValue:
    source_id: str
    external_match_id: str
    observation_id: int
    value: Any

@dataclass(frozen=True, slots=True)
class ObservationConflict:
    canonical_match_id: str
    entity_type: str
    field: str
    values: tuple[ConflictValue, ...]

def _freeze(value: Any) -> str:
    import json
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)

def detect_observation_conflicts(observations: Iterable[MatchObservation], *, approved_canonical_ids: Mapping[tuple[str, str], str]) -> tuple[ObservationConflict, ...]:
    """Compare latest-per-provider observations using active approved crosswalk IDs.

    Unmapped identities are ignored. Missing fields are not interpreted as null.
    Findings indicate disagreement only; they do not select authoritative truth.
    """
    if not isinstance(approved_canonical_ids, Mapping):
        raise ValueError("approved_canonical_ids must be a mapping")
    mappings: dict[tuple[str, str], str] = {}
    for identity, canonical in approved_canonical_ids.items():
        if not isinstance(identity, tuple) or len(identity) != 2 or any(not isinstance(x, str) or not x.strip() for x in identity):
            raise ValueError("crosswalk keys must be (source_id, external_match_id) strings")
        if not isinstance(canonical, str) or not canonical.strip():
            raise ValueError("canonical match IDs must be non-empty strings")
        mappings[(identity[0].strip(), identity[1].strip())] = canonical.strip()

    latest: dict[tuple[str, str, str, str], MatchObservation] = {}
    for index, observation in enumerate(observations):
        if not isinstance(observation, MatchObservation):
            raise ValueError(f"observations[{index}] must be a MatchObservation")
        canonical = mappings.get((observation.source_id, observation.external_match_id))
        if canonical is None:
            continue
        key = (canonical, observation.entity_type, observation.source_id, observation.external_match_id)
        previous = latest.get(key)
        if previous is None or (observation.observed_at_utc, observation.observation_id) > (previous.observed_at_utc, previous.observation_id):
            latest[key] = observation

    grouped: dict[tuple[str, str], list[MatchObservation]] = {}
    for (canonical, entity_type, _source, _external), observation in latest.items():
        grouped.setdefault((canonical, entity_type), []).append(observation)

    findings: list[ObservationConflict] = []
    for (canonical, entity_type), rows in sorted(grouped.items()):
        fields = FIXTURE_FIELDS if entity_type == "fixture" else RESULT_FIELDS
        for field in fields:
            distinct: dict[str, list[ConflictValue]] = {}
            for observation in rows:
                if field not in observation.payload:
                    continue
                encoded = _freeze(observation.payload[field])
                distinct.setdefault(encoded, []).append(ConflictValue(
                    observation.source_id, observation.external_match_id,
                    observation.observation_id, observation.payload[field],
                ))
            if len(distinct) > 1:
                values = tuple(sorted(
                    (item for group in distinct.values() for item in group),
                    key=lambda item: (item.source_id, item.external_match_id, item.observation_id),
                ))
                findings.append(ObservationConflict(canonical, entity_type, field, values))
    return tuple(findings)

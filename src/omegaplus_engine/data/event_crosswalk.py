"""Explicit provider-event to canonical-fixture reconciliation."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import re
import unicodedata
from typing import Iterable, Mapping

from omegaplus_engine.data.ingest import MatchRecord


@dataclass(frozen=True, slots=True)
class ProviderEvent:
    provider_event_id: str
    kickoff_utc: datetime
    home_team: str
    away_team: str
    source: str

    def __post_init__(self) -> None:
        for field in ("provider_event_id", "home_team", "away_team", "source"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        if (
            not isinstance(self.kickoff_utc, datetime)
            or self.kickoff_utc.tzinfo is None
            or self.kickoff_utc.utcoffset() is None
        ):
            raise ValueError("kickoff_utc must be timezone-aware")


@dataclass(frozen=True, slots=True)
class EventCrosswalkRow:
    provider: str
    provider_event_id: str
    canonical_match_id: str
    kickoff_delta_seconds: int
    canonical_home_team: str
    canonical_away_team: str


@dataclass(frozen=True, slots=True)
class EventCrosswalkResult:
    mapped: tuple[EventCrosswalkRow, ...]
    unmatched_provider_event_ids: tuple[str, ...]


def normalize_team_name(value: str) -> str:
    """Normalize accents/case/punctuation while preserving meaningful tokens."""
    if not isinstance(value, str) or not value.strip():
        raise ValueError("team name must be a non-empty string")
    decomposed = unicodedata.normalize("NFKD", value.casefold())
    ascii_text = "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )
    return " ".join(re.findall(r"[a-z0-9]+", ascii_text))


def _team_key(name: str, aliases: Mapping[str, str]) -> str:
    normalized = normalize_team_name(name)
    alias_lookup = {
        normalize_team_name(source): normalize_team_name(target)
        for source, target in aliases.items()
    }
    return alias_lookup.get(normalized, normalized)


def build_event_crosswalk(
    events: Iterable[ProviderEvent],
    canonical_matches: Iterable[MatchRecord],
    *,
    team_aliases: Mapping[str, str] | None = None,
    kickoff_tolerance: timedelta = timedelta(minutes=15),
    require_complete: bool = False,
) -> EventCrosswalkResult:
    """Match provider events to canonical fixtures without fuzzy guessing.

    Team names must match after conservative Unicode/punctuation normalization
    or an explicit provider-name -> canonical-name alias. Home/away orientation
    is preserved. A unique candidate inside the kickoff tolerance is required.
    """
    if kickoff_tolerance < timedelta(0):
        raise ValueError("kickoff_tolerance cannot be negative")
    aliases = team_aliases or {}
    matches = tuple(canonical_matches)
    if not matches:
        raise ValueError("canonical match dataset is empty")
    ids = [match.match_id for match in matches]
    if len(ids) != len(set(ids)):
        raise ValueError("canonical match IDs must be unique before crosswalking")

    indexed: list[tuple[MatchRecord, str, str]] = []
    for match in matches:
        indexed.append((
            match,
            normalize_team_name(match.home_team),
            normalize_team_name(match.away_team),
        ))

    seen_events: set[tuple[str, str]] = set()
    mapped: list[EventCrosswalkRow] = []
    unmatched: list[str] = []
    for event in events:
        identity = (event.source, event.provider_event_id)
        if identity in seen_events:
            raise ValueError(f"duplicate provider event ID: {identity}")
        seen_events.add(identity)
        home_key = _team_key(event.home_team, aliases)
        away_key = _team_key(event.away_team, aliases)
        event_kickoff = event.kickoff_utc.astimezone(timezone.utc)
        candidates: list[tuple[MatchRecord, int]] = []
        for match, canonical_home, canonical_away in indexed:
            if home_key != canonical_home or away_key != canonical_away:
                continue
            delta = abs(
                int((match.kickoff_utc.astimezone(timezone.utc) - event_kickoff).total_seconds())
            )
            if delta <= kickoff_tolerance.total_seconds():
                candidates.append((match, delta))
        if not candidates:
            unmatched.append(event.provider_event_id)
            continue
        if len(candidates) > 1:
            raise ValueError(
                f"provider event {event.provider_event_id} matches multiple canonical fixtures"
            )
        match, delta = candidates[0]
        mapped.append(EventCrosswalkRow(
            provider=event.source,
            provider_event_id=event.provider_event_id,
            canonical_match_id=match.match_id,
            kickoff_delta_seconds=delta,
            canonical_home_team=match.home_team,
            canonical_away_team=match.away_team,
        ))

    if require_complete and unmatched:
        raise ValueError(
            "provider events without canonical fixture matches: "
            + ", ".join(unmatched[:10])
        )
    return EventCrosswalkResult(
        mapped=tuple(sorted(mapped, key=lambda row: (row.provider, row.provider_event_id))),
        unmatched_provider_event_ids=tuple(sorted(unmatched)),
    )

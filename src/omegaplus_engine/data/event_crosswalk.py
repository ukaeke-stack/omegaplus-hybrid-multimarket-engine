"""Explicit provider-event to canonical-fixture reconciliation."""
from __future__ import annotations

import csv
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
import re
import unicodedata
from pathlib import Path
from typing import Iterable, Mapping

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.market_odds import MarketQuote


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
    canonical_matches: Iterable[MatchRecord | CanonicalMatchV2],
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
        if (
            getattr(match, "date_precision", "timestamp") != "timestamp"
            or match.kickoff_utc is None
        ):
            raise ValueError(
                "date-only canonical records cannot be used for odds event matching"
            )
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
            delta_seconds = abs(
                (
                    match.kickoff_utc.astimezone(timezone.utc) - event_kickoff
                ).total_seconds()
            )
            if delta_seconds <= kickoff_tolerance.total_seconds():
                candidates.append((match, int(round(delta_seconds))))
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



def remap_market_quotes_to_canonical_ids(
    quotes: Iterable[MarketQuote],
    crosswalk: EventCrosswalkResult,
    *,
    require_all: bool = True,
) -> tuple[MarketQuote, ...]:
    """Replace provider event IDs with canonical fixture IDs using an audited map."""
    mapping: dict[tuple[str, str], str] = {}
    for row in crosswalk.mapped:
        key = (row.provider, row.provider_event_id)
        if key in mapping and mapping[key] != row.canonical_match_id:
            raise ValueError(f"conflicting crosswalk targets for provider event {key}")
        mapping[key] = row.canonical_match_id

    remapped: list[MarketQuote] = []
    missing: list[str] = []
    for quote in quotes:
        key = (quote.source, quote.match_id)
        canonical_id = mapping.get(key)
        if canonical_id is None:
            missing.append(quote.match_id)
            continue
        remapped.append(replace(quote, match_id=canonical_id))
    if require_all and missing:
        raise ValueError(
            "odds quotes have no canonical fixture mapping: "
            + ", ".join(sorted(set(missing))[:10])
        )
    return tuple(remapped)


def write_event_crosswalk_csv(
    result: EventCrosswalkResult,
    path: str | Path,
) -> Path:
    """Write mapped and unmatched provider events to one auditable CSV."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "status", "provider", "provider_event_id", "canonical_match_id",
        "kickoff_delta_seconds", "canonical_home_team", "canonical_away_team",
    ]
    with destination.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in result.mapped:
            writer.writerow({
                "status": "mapped",
                "provider": row.provider,
                "provider_event_id": row.provider_event_id,
                "canonical_match_id": row.canonical_match_id,
                "kickoff_delta_seconds": row.kickoff_delta_seconds,
                "canonical_home_team": row.canonical_home_team,
                "canonical_away_team": row.canonical_away_team,
            })
        for event_id in result.unmatched_provider_event_ids:
            writer.writerow({
                "status": "unmatched",
                "provider_event_id": event_id,
            })
    return destination

"""Conservative cross-provider fixture reconciliation."""
from __future__ import annotations

import re
from bisect import bisect_left, bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Iterable

from omegaplus_engine.data.competition_mapping import CompetitionMapping
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.team_mapping import TeamMapping


@dataclass(frozen=True, slots=True)
class FixturePair:
    left: MatchRecord
    right: MatchRecord
    kickoff_delta_seconds: float
    score_conflict: bool


@dataclass(frozen=True, slots=True)
class ReconciliationResult:
    matched: tuple[FixturePair, ...]
    ambiguous_left_ids: tuple[str, ...]
    ambiguous_right_ids: tuple[str, ...]
    unmatched_left_ids: tuple[str, ...]
    unmatched_right_ids: tuple[str, ...]
    score_conflict_pairs: tuple[FixturePair, ...]


def _identity(value: str) -> str:
    """Normalize case and separators only; this is not fuzzy similarity."""
    normalized = re.sub(r"[^a-z0-9]+", "", value.casefold())
    if not normalized:
        raise ValueError("fixture identity fields must contain at least one letter or digit")
    return normalized


def _validate_batch(records: tuple[MatchRecord, ...], label: str) -> str | None:
    """Fail closed on malformed records, mixed providers, or duplicate IDs."""
    seen: set[str] = set()
    source: str | None = None
    for index, record in enumerate(records):
        if not isinstance(record, MatchRecord):
            raise ValueError(f"{label}[{index}] must be a MatchRecord")
        for field in ("match_id", "source", "competition", "home_team", "away_team"):
            value = getattr(record, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{label}[{index}].{field} must be a non-empty string")
        if record.match_id in seen:
            raise ValueError(f"{label} contains duplicate match_id {record.match_id!r}")
        seen.add(record.match_id)
        if source is None:
            source = record.source.strip()
        elif record.source.strip().casefold() != source.casefold():
            raise ValueError(f"{label} must contain records from exactly one provider")
        if (not isinstance(record.kickoff_utc, datetime)
                or record.kickoff_utc.tzinfo is None
                or record.kickoff_utc.utcoffset() is None):
            raise ValueError(f"{label}[{index}].kickoff_utc must be timezone-aware")
        if (not isinstance(record.retrieved_at_utc, datetime)
                or record.retrieved_at_utc.tzinfo is None
                or record.retrieved_at_utc.utcoffset() is None):
            raise ValueError(f"{label}[{index}].retrieved_at_utc must be timezone-aware")
        if record.season is not None and (not isinstance(record.season, str) or not record.season.strip()):
            raise ValueError(f"{label}[{index}].season must be a non-empty string when supplied")
        if record.retrieved_at_utc.astimezone(timezone.utc) < record.kickoff_utc.astimezone(timezone.utc):
            raise ValueError(
                f"{label}[{index}].retrieved_at_utc cannot precede kickoff_utc"
            )
        for field in ("home_goals", "away_goals"):
            value = getattr(record, field)
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(f"{label}[{index}].{field} must be a non-negative integer")
    return source


def _epoch_microseconds(value: datetime) -> int:
    """Convert an aware datetime to an exact, overflow-safe UTC sort key."""
    utc_value = value.astimezone(timezone.utc)
    whole_seconds = (
        utc_value.toordinal() * 86_400
        + utc_value.hour * 3_600
        + utc_value.minute * 60
        + utc_value.second
    )
    return whole_seconds * 1_000_000 + utc_value.microsecond


def reconcile_provider_records(
    left_records: Iterable[MatchRecord],
    right_records: Iterable[MatchRecord],
    *,
    team_mapping: TeamMapping | None = None,
    competition_mapping: CompetitionMapping | None = None,
    kickoff_tolerance: timedelta = timedelta(minutes=15),
) -> ReconciliationResult:
    """Pair sole one-to-one candidates; preserve source IDs and flag conflicts.

    Each side must be a single-provider batch, and the providers must differ.
    Ambiguous candidates are never paired and source records are never modified.
    """
    if not isinstance(kickoff_tolerance, timedelta):
        raise ValueError("kickoff_tolerance must be a timedelta")
    if kickoff_tolerance < timedelta(0):
        raise ValueError("kickoff_tolerance cannot be negative")

    left, right = tuple(left_records), tuple(right_records)
    left_source = _validate_batch(left, "left_records")
    right_source = _validate_batch(right, "right_records")
    if (left_source is not None and right_source is not None
            and left_source.casefold() == right_source.casefold()):
        raise ValueError("left_records and right_records must come from different providers")

    mapping = team_mapping if team_mapping is not None else TeamMapping()
    competitions = competition_mapping if competition_mapping is not None else CompetitionMapping()

    def key(record: MatchRecord) -> tuple[str, str, str, str]:
        comp = competitions.resolve(record.competition, provider=record.source)
        home = mapping.resolve(record.home_team, provider=record.source, competition=record.competition)
        away = mapping.resolve(record.away_team, provider=record.source, competition=record.competition)
        # Missing season is deliberately distinct from a known season: never
        # infer a season from dates or provider labels during identity matching.
        season = _identity(record.season) if record.season is not None else ""
        return season, _identity(comp), _identity(home), _identity(away)

    left_keys = [key(record) for record in left]
    right_keys = [key(record) for record in right]
    tolerance_microseconds = (
        (kickoff_tolerance.days * 86_400 + kickoff_tolerance.seconds) * 1_000_000
        + kickoff_tolerance.microseconds
    )
    # Index right-side kickoffs by normalized fixture identity. This replaces
    # the previous full left×right scan with sorted range lookups; dense
    # ambiguous windows still enumerate every real candidate edge.
    right_by_key: dict[tuple[str, str, str, str], list[tuple[int, int]]] = {}
    for j, record in enumerate(right):
        right_by_key.setdefault(right_keys[j], []).append(
            (_epoch_microseconds(record.kickoff_utc), j)
        )
    right_times: dict[tuple[str, str, str, str], list[int]] = {}
    for identity, entries in right_by_key.items():
        entries.sort()
        right_times[identity] = [instant for instant, _ in entries]

    # Sparse adjacency maps avoid allocating an empty list for every input
    # record. Iterate the sorted window by index rather than slicing it, which
    # would allocate a temporary list proportional to the candidate count.
    candidates: dict[int, list[int]] = {}
    reverse: dict[int, list[int]] = {}
    for i, record in enumerate(left):
        identity = left_keys[i]
        entries = right_by_key.get(identity)
        if not entries:
            continue
        instant = _epoch_microseconds(record.kickoff_utc)
        times = right_times[identity]
        start = bisect_left(times, instant - tolerance_microseconds)
        stop = bisect_right(times, instant + tolerance_microseconds)
        for position in range(start, stop):
            j = entries[position][1]
            candidates.setdefault(i, []).append(j)
            reverse.setdefault(j, []).append(i)

    matched: list[FixturePair] = []
    ambiguous_left: set[int] = set()
    ambiguous_right: set[int] = set()
    for i, possible in candidates.items():
        if len(possible) != 1:
            ambiguous_left.add(i)
            ambiguous_right.update(possible)
            continue
        j = possible[0]
        competing_left = reverse[j]
        if len(competing_left) != 1:
            ambiguous_left.update(competing_left)
            ambiguous_right.add(j)
            continue
        lrec, rrec = left[i], right[j]
        conflict = (lrec.home_goals, lrec.away_goals) != (rrec.home_goals, rrec.away_goals)
        matched.append(FixturePair(
            left=lrec, right=rrec,
            kickoff_delta_seconds=abs(
                (lrec.kickoff_utc.astimezone(timezone.utc)
                 - rrec.kickoff_utc.astimezone(timezone.utc)).total_seconds()
            ),
            score_conflict=conflict,
        ))

    matched_left = {pair.left.match_id for pair in matched}
    matched_right = {pair.right.match_id for pair in matched}
    return ReconciliationResult(
        matched=tuple(matched),
        ambiguous_left_ids=tuple(sorted(left[i].match_id for i in ambiguous_left)),
        ambiguous_right_ids=tuple(sorted(right[j].match_id for j in ambiguous_right)),
        unmatched_left_ids=tuple(sorted(
            r.match_id for i, r in enumerate(left)
            if r.match_id not in matched_left and i not in ambiguous_left
        )),
        unmatched_right_ids=tuple(sorted(
            r.match_id for j, r in enumerate(right)
            if r.match_id not in matched_right and j not in ambiguous_right
        )),
        score_conflict_pairs=tuple(pair for pair in matched if pair.score_conflict),
    )

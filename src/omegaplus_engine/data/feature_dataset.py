"""Leakage-aware feature dataset construction from canonical v2 records.

Only verified kickoff timestamps enter this builder. Date-only rows are counted
as exclusions, never assigned synthetic times. Features for each target use
strictly earlier kickoffs and reviewed team aliases only.
"""
from __future__ import annotations

from bisect import bisect_right, insort
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
import heapq
from typing import Mapping, Sequence
import re

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, to_feature_match_record
from omegaplus_engine.data.schema_v3 import CanonicalMatchV3
from omegaplus_engine.data.availability_evidence import AvailabilityEvidence
from omegaplus_engine.data.feature_snapshot import (
    FeatureValueSnapshot, build_feature_value_snapshot,
)
from omegaplus_engine.data.team_mapping import TeamMapping


def _verified_result_matches_record(
    evidence: AvailabilityEvidence, record: CanonicalMatchV2 | CanonicalMatchV3
) -> bool:
    """Require reviewed evidence to identify the exact canonical fixture and score.

    Name comparison is deliberately conservative: aliases must be resolved
    before evidence is attached rather than guessed inside the training gate.
    """
    if evidence.subject != "result" or evidence.review_status != "verified":
        return False
    normalize = lambda value: " ".join(value.casefold().split())
    if normalize(evidence.observed_home_team or "") != normalize(record.home_team):
        return False
    if normalize(evidence.observed_away_team or "") != normalize(record.away_team):
        return False
    score = re.fullmatch(r"\s*(\d+)\s*[-:]\s*(\d+)\s*", evidence.observed_score or "")
    return bool(
        score
        and int(score.group(1)) == record.home_goals
        and int(score.group(2)) == record.away_goals
    )


@dataclass(frozen=True, slots=True)
class FeatureExample:
    match_id: str
    kickoff_utc: datetime
    competition_id: str
    home_team: str
    away_team: str
    features: dict
    target_over_2_5: bool
    home_goals: int
    away_goals: int
    sport_id: str | None = None


@dataclass(frozen=True, slots=True)
class FeatureDataset:
    examples: tuple[FeatureExample, ...]
    input_rows: int
    timestamped_rows: int
    date_only_excluded: int
    availability_excluded_targets: int = 0
    availability_excluded_history_observations: int = 0


def _add_match_to_team_history(
    state: dict, source: CanonicalMatchV2, home_name: str, away_name: str, window: int
) -> None:
    """Insert one newly observable result in kickoff order per team/venue."""
    home_key, away_key = home_name.strip().casefold(), away_name.strip().casefold()
    entries = (
        ("overall", home_key, source.home_goals, source.away_goals),
        ("overall", away_key, source.away_goals, source.home_goals),
        ("home", home_key, source.home_goals, source.away_goals),
        ("away", away_key, source.away_goals, source.home_goals),
    )
    for bucket, team_key, scored, conceded in entries:
        recent = state[bucket][team_key]
        insort(recent, (source.kickoff_utc, source.match_id, scored, conceded))
        if len(recent) > window:
            del recent[0]


def _summarize_recent(appearances: Sequence[tuple]) -> dict:
    count = len(appearances)
    return {
        "matches": count,
        "goals_for_per_match": (sum(item[2] for item in appearances) / count) if count else None,
        "goals_against_per_match": (sum(item[3] for item in appearances) / count) if count else None,
    }


def _features_from_team_history(
    state: dict, *, home_team: str, away_team: str, kickoff_utc: datetime, window: int
) -> dict:
    home_key, away_key = home_team.strip().casefold(), away_team.strip().casefold()
    return {
        "feature_cutoff_utc": kickoff_utc.isoformat(),
        "window": window,
        "home_team": {
            "overall": _summarize_recent(state["overall"][home_key]),
            "home_venue": _summarize_recent(state["home"][home_key]),
        },
        "away_team": {
            "overall": _summarize_recent(state["overall"][away_key]),
            "away_venue": _summarize_recent(state["away"][away_key]),
        },
        "feature_policy": "strictly_before_target_kickoff",
    }


def build_v2_feature_dataset(
    records: Sequence[CanonicalMatchV2 | CanonicalMatchV3],
    *,
    team_mapping: TeamMapping | None = None,
    window: int = 5,
    availability_evidence: Mapping[str | tuple[str, str], AvailabilityEvidence] | None = None,
    training_cutoff_utc: datetime | None = None,
) -> FeatureDataset:
    """Build leakage-safe rolling examples with bounded per-team histories.

    Records are processed chronologically. A result enters the rolling state
    only after its kickoff and, in strict mode, only when reviewed evidence
    proves it was observable by the target kickoff. Equal-kickoff fixtures are
    processed as a group and never enter one another's histories.
    """
    if not records:
        raise ValueError("records must not be empty")
    identities = [(getattr(row, "sport_id", None), row.match_id) for row in records]
    if len(set(identities)) != len(identities):
        raise ValueError("duplicate (sport_id, match_id) identities are not allowed")
    scopes_by_match_id: dict[str, str | None] = {}
    for sport_id, match_id in identities:
        if match_id in scopes_by_match_id and (
            sport_id is None or scopes_by_match_id[match_id] is None
        ):
            raise ValueError(
                "ambiguous match_id collision between scoped and unscoped records"
            )
        scopes_by_match_id.setdefault(match_id, sport_id)
    if any(getattr(row, "sport_id", None) not in (None, "football") for row in records):
        raise ValueError("Over 2.5 feature datasets accept football records only")
    if isinstance(window, bool) or not isinstance(window, int) or window < 1:
        raise ValueError("window must be a positive integer")
    strict_mode = availability_evidence is not None or training_cutoff_utc is not None
    if strict_mode and (availability_evidence is None or training_cutoff_utc is None):
        raise ValueError("availability_evidence and training_cutoff_utc must be supplied together")
    if strict_mode and not isinstance(availability_evidence, Mapping):
        raise ValueError("availability_evidence must be a mapping of match IDs to evidence records")
    if strict_mode and (
        not isinstance(training_cutoff_utc, datetime)
        or training_cutoff_utc.tzinfo is None
        or training_cutoff_utc.utcoffset() is None
    ):
        raise ValueError("training_cutoff_utc must be a timezone-aware datetime")
    if strict_mode:
        for key, evidence in availability_evidence.items():
            if not isinstance(evidence, AvailabilityEvidence):
                raise ValueError("availability_evidence values must be AvailabilityEvidence records")
            if isinstance(key, tuple):
                if len(key) != 2 or key != (evidence.sport_id, evidence.match_id):
                    raise ValueError("sport-scoped availability key must equal (evidence.sport_id, evidence.match_id)")
            elif key != evidence.match_id or evidence.sport_id is not None:
                raise ValueError("legacy availability key requires matching unscoped evidence")
            if evidence.subject != "result":
                raise ValueError("feature history requires result availability evidence")

    timestamped = [
        row for row in records
        if row.date_precision == "timestamp" and row.kickoff_utc is not None
    ]
    timestamped.sort(key=lambda row: (row.kickoff_utc, getattr(row, "sport_id", None) or "", row.match_id))
    mapping = team_mapping or TeamMapping()
    normalized = []
    for source in timestamped:
        normalized.append((
            source,
            mapping.resolve(source.home_team, provider=source.source, competition=source.competition_id),
            mapping.resolve(source.away_team, provider=source.source, competition=source.competition_id),
        ))

    def valid_result_evidence(source: CanonicalMatchV2 | CanonicalMatchV3) -> AvailabilityEvidence | None:
        if not strict_mode:
            return None
        sport_id = getattr(source, "sport_id", None)
        if sport_id is not None:
            item = availability_evidence.get((sport_id, source.match_id))
            if item is None or item.sport_id != sport_id:
                return None
        else:
            item = availability_evidence.get(source.match_id)
        if (
            item is None
            or item.match_id != source.match_id
            or item.sport_id != sport_id
            or item.availability_bound_at_utc is None
            or item.availability_bound_at_utc <= source.kickoff_utc
            or not _verified_result_matches_record(item, source)
        ):
            return None
        return item

    def new_sport_history():
        return {
            "overall": defaultdict(list),
            "home": defaultdict(list),
            "away": defaultdict(list),
        }

    state_by_sport = defaultdict(new_sport_history)
    pending: list[tuple[datetime, int, CanonicalMatchV2 | CanonicalMatchV3, str, str]] = []
    examples = []
    availability_excluded_targets = 0
    availability_excluded_history_observations = 0
    next_history_index = 0

    for source, home_name, away_name in normalized:
        kickoff = source.kickoff_utc
        # Queue only fixtures whose kickoff is strictly earlier than this target.
        while (
            next_history_index < len(normalized)
            and normalized[next_history_index][0].kickoff_utc < kickoff
        ):
            historical, historical_home, historical_away = normalized[next_history_index]
            if strict_mode:
                evidence = valid_result_evidence(historical)
                if evidence is not None:
                    heapq.heappush(
                        pending,
                        (evidence.availability_bound_at_utc, next_history_index, historical, historical_home, historical_away),
                    )
            else:
                _add_match_to_team_history(
                    state_by_sport[getattr(historical, "sport_id", None)],
                    historical, historical_home, historical_away, window,
                )
            next_history_index += 1

        if strict_mode:
            while pending and pending[0][0] <= kickoff:
                _, _, historical, historical_home, historical_away = heapq.heappop(pending)
                _add_match_to_team_history(
                    state_by_sport[getattr(historical, "sport_id", None)],
                    historical, historical_home, historical_away, window,
                )

            label_evidence = valid_result_evidence(source)
            if (
                label_evidence is None
                or not label_evidence.is_usable_by(training_cutoff_utc)
            ):
                availability_excluded_targets += 1
                continue
            same_sport_prior = [
                row for row in timestamped
                if getattr(row, "sport_id", None) == getattr(source, "sport_id", None)
                and row.kickoff_utc < kickoff
            ]
            same_sport_bounds = [
                item.availability_bound_at_utc
                for row in same_sport_prior
                if (item := valid_result_evidence(row)) is not None
            ]
            prior_count = len(same_sport_prior)
            available_prior_count = bisect_right(sorted(same_sport_bounds), kickoff)
            availability_excluded_history_observations += max(
                0, prior_count - available_prior_count
            )

        features = _features_from_team_history(
            state_by_sport[getattr(source, "sport_id", None)],
            home_team=home_name, away_team=away_name,
            kickoff_utc=kickoff, window=window,
        )
        examples.append(FeatureExample(
            match_id=source.match_id,
            kickoff_utc=kickoff,
            competition_id=source.competition_id,
            home_team=home_name,
            away_team=away_name,
            features=features,
            target_over_2_5=source.over_2_5,
            home_goals=source.home_goals,
            away_goals=source.away_goals,
            sport_id=getattr(source, "sport_id", None),
        ))

    return FeatureDataset(
        examples=tuple(examples),
        input_rows=len(records),
        timestamped_rows=len(timestamped),
        date_only_excluded=len(records) - len(timestamped),
        availability_excluded_targets=availability_excluded_targets,
        availability_excluded_history_observations=availability_excluded_history_observations,
    )


def snapshot_feature_dataset(
    dataset: FeatureDataset,
    *,
    dataset_id: str,
    feature_generation_version: str,
    source_dataset_sha256: str,
) -> FeatureValueSnapshot:
    """Create a model-input-only integrity snapshot from a built feature dataset.

    The snapshot builder selects pre-match identity/features and deliberately
    excludes target labels and final scores held on FeatureExample.
    """
    if not isinstance(dataset, FeatureDataset):
        raise ValueError("dataset must be a FeatureDataset")
    return build_feature_value_snapshot(
        dataset.examples,
        dataset_id=dataset_id,
        feature_generation_version=feature_generation_version,
        source_dataset_sha256=source_dataset_sha256,
    )

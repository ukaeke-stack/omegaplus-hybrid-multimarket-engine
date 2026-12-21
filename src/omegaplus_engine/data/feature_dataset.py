"""Leakage-aware feature dataset construction from canonical v2 records.

Only verified kickoff timestamps enter this builder. Date-only rows are counted
as exclusions, never assigned synthetic times. Features for each target use
strictly earlier kickoffs and reviewed team aliases only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Mapping, Sequence
import re

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, to_feature_match_record
from omegaplus_engine.data.availability_evidence import AvailabilityEvidence
from omegaplus_engine.data.feature_snapshot import (
    FeatureValueSnapshot, build_feature_value_snapshot,
)
from omegaplus_engine.data.team_mapping import TeamMapping
from omegaplus_engine.features.pre_match import build_team_form_features


def _verified_result_matches_record(
    evidence: AvailabilityEvidence, record: CanonicalMatchV2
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


@dataclass(frozen=True, slots=True)
class FeatureDataset:
    examples: tuple[FeatureExample, ...]
    input_rows: int
    timestamped_rows: int
    date_only_excluded: int
    availability_excluded_targets: int = 0
    availability_excluded_history_observations: int = 0


def build_v2_feature_dataset(
    records: Sequence[CanonicalMatchV2],
    *,
    team_mapping: TeamMapping | None = None,
    window: int = 5,
    availability_evidence: Mapping[str, AvailabilityEvidence] | None = None,
    training_cutoff_utc: datetime | None = None,
) -> FeatureDataset:
    """Build one pre-match example per timestamped fixture.

    The feature history is restricted to matches with kickoff strictly before
    the target kickoff. Equal-kickoff matches are excluded from each other's
    histories because their within-time order is unknown. Alias resolution is
    scoped by provider and competition; unresolved names remain unchanged.
    """
    if not records:
        raise ValueError("records must not be empty")
    if len({row.match_id for row in records}) != len(records):
        raise ValueError("duplicate match_id values are not allowed")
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
            if key != evidence.match_id:
                raise ValueError("availability evidence mapping key must equal evidence.match_id")
            if evidence.subject != "result":
                raise ValueError("feature history requires result availability evidence")

    timestamped = [row for row in records if row.date_precision == "timestamp" and row.kickoff_utc is not None]
    legacy_rows = [to_feature_match_record(row) for row in timestamped]
    mapping = team_mapping or TeamMapping()

    normalized = []
    for source, row in zip(timestamped, legacy_rows):
        normalized.append((
            source,
            row,
            mapping.resolve(row.home_team, provider=source.source, competition=source.competition_id),
            mapping.resolve(row.away_team, provider=source.source, competition=source.competition_id),
        ))

    examples = []
    availability_excluded_targets = 0
    availability_excluded_history_observations = 0
    for source, target, home_name, away_name in normalized:
        if strict_mode:
            label_evidence = availability_evidence.get(source.match_id)
            label_bound = (
                label_evidence.availability_bound_at_utc
                if label_evidence is not None else None
            )
            if (
                label_evidence is None
                or label_evidence.match_id != source.match_id
                or label_bound is None
                or label_bound <= target.kickoff_utc
                or not label_evidence.is_usable_by(training_cutoff_utc)
                or not _verified_result_matches_record(label_evidence, source)
            ):
                availability_excluded_targets += 1
                continue
        history = []
        for historical_source, historical, _, _ in normalized:
            if historical.kickoff_utc >= target.kickoff_utc:
                continue
            if strict_mode:
                history_evidence = availability_evidence.get(historical_source.match_id)
                history_bound = (
                    history_evidence.availability_bound_at_utc
                    if history_evidence is not None else None
                )
                if (
                    history_evidence is None
                    or history_evidence.match_id != historical_source.match_id
                    or history_bound is None
                    or history_bound <= historical.kickoff_utc
                    or not history_evidence.is_usable_by(target.kickoff_utc)
                    or not _verified_result_matches_record(history_evidence, historical_source)
                ):
                    availability_excluded_history_observations += 1
                    continue
            history.append(type(historical)(
                match_id=historical.match_id,
                kickoff_utc=historical.kickoff_utc,
                competition=historical.competition,
                home_team=mapping.resolve(
                    historical.home_team, provider=historical_source.source,
                    competition=historical_source.competition_id,
                ),
                away_team=mapping.resolve(
                    historical.away_team, provider=historical_source.source,
                    competition=historical_source.competition_id,
                ),
                home_goals=historical.home_goals,
                away_goals=historical.away_goals,
                source=historical.source,
                retrieved_at_utc=historical.retrieved_at_utc,
            ))
        features = build_team_form_features(
            history,
            home_team=home_name,
            away_team=away_name,
            kickoff_utc=target.kickoff_utc,
            window=window,
        )
        examples.append(FeatureExample(
            match_id=source.match_id,
            kickoff_utc=target.kickoff_utc,
            competition_id=source.competition_id,
            home_team=home_name,
            away_team=away_name,
            features=features,
            target_over_2_5=source.over_2_5,
            home_goals=source.home_goals,
            away_goals=source.away_goals,
        ))

    examples.sort(key=lambda item: (item.kickoff_utc, item.match_id))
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

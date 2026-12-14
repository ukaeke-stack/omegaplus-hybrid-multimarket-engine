"""Leakage-aware feature dataset construction from canonical v2 records.

Only verified kickoff timestamps enter this builder. Date-only rows are counted
as exclusions, never assigned synthetic times. Features for each target use
strictly earlier kickoffs and reviewed team aliases only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, to_feature_match_record
from omegaplus_engine.data.team_mapping import TeamMapping
from omegaplus_engine.features.pre_match import build_team_form_features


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
    training_eligible_rows: int
    licence_excluded: int


def build_v2_feature_dataset(
    records: Sequence[CanonicalMatchV2],
    *,
    team_mapping: TeamMapping | None = None,
    approved_training_licences: Sequence[str] = (),
    window: int = 5,
) -> FeatureDataset:
    """Build one pre-match example per timestamped fixture.

    The feature history is restricted to licence-approved matches with kickoff
    strictly before the target kickoff. Equal-kickoff matches are excluded from each other's
    histories because their within-time order is unknown. Alias resolution is
    scoped by provider and competition; unresolved names remain unchanged. Only
    rows whose normalized upstream licence appears in the explicit allowlist
    may enter either feature histories or target examples. The empty default
    therefore produces no training examples.
    """
    if not records:
        raise ValueError("records must not be empty")
    if len({row.match_id for row in records}) != len(records):
        raise ValueError("duplicate match_id values are not allowed")
    if isinstance(window, bool) or not isinstance(window, int) or window < 1:
        raise ValueError("window must be a positive integer")

    approved = set()
    for licence in approved_training_licences:
        if not isinstance(licence, str) or not licence.strip():
            raise ValueError("approved_training_licences must contain non-empty strings")
        approved.add(" ".join(licence.strip().casefold().replace("_", " ").split()))

    timestamped = [
        row for row in records
        if row.date_precision == "timestamp" and row.kickoff_utc is not None
    ]
    training_rows = [
        row for row in timestamped
        if " ".join(row.upstream_licence.strip().casefold().replace("_", " ").split()) in approved
    ]
    legacy_rows = [to_feature_match_record(row) for row in training_rows]
    mapping = team_mapping or TeamMapping()

    normalized = []
    for source, row in zip(training_rows, legacy_rows):
        normalized.append((
            source,
            row,
            mapping.resolve(row.home_team, provider=source.source, competition=source.competition_id),
            mapping.resolve(row.away_team, provider=source.source, competition=source.competition_id),
        ))

    examples = []
    for source, target, home_name, away_name in normalized:
        history = []
        for historical_source, historical, _, _ in normalized:
            # A past kickoff is not enough: its settled result must also have
            # been available before this target's kickoff.
            if historical.kickoff_utc >= target.kickoff_utc:
                continue
            if historical.retrieved_at_utc.tzinfo is None or historical.retrieved_at_utc.utcoffset() is None:
                raise ValueError("historical retrieved_at_utc must be timezone-aware")
            if historical.retrieved_at_utc.astimezone(target.kickoff_utc.tzinfo) >= target.kickoff_utc:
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
        training_eligible_rows=len(training_rows),
        licence_excluded=len(timestamped) - len(training_rows),
    )

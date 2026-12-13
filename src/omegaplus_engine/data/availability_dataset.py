"""Training examples whose labels and historical features respect result availability."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence

from omegaplus_engine.data.feature_dataset import FeatureExample
from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_versions import ResultVersion, result_as_of, validate_result_ledger
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.team_mapping import TeamMapping
from omegaplus_engine.features.pre_match import build_team_form_features


@dataclass(frozen=True, slots=True)
class AvailabilityAwareDataset:
    examples: tuple[FeatureExample, ...]
    input_fixtures: int
    timestamped_fixtures: int
    date_only_excluded: int
    missing_final_result_at_training_cutoff: int
    void_at_training_cutoff: int
    historical_results_unavailable_at_kickoff: int
    training_as_of_utc: datetime


def _as_utc(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def build_availability_aware_v2_feature_dataset(
    records: Sequence[CanonicalMatchV2],
    result_versions: Sequence[ResultVersion],
    *,
    training_as_of_utc: datetime,
    team_mapping: TeamMapping | None = None,
    window: int = 5,
) -> AvailabilityAwareDataset:
    """Build supervised examples without using results before they were observed.

    A target receives a label only if its provider's final result was recorded
    by the declared training cutoff. For a target's pre-match features, each
    historical fixture must both have an earlier kickoff and have a final
    result revision recorded no later than that target kickoff. Thus a delayed
    feed or a later correction cannot silently enter an earlier feature vector.

    Result streams are selected by the exact source recorded on each canonical
    fixture. Provider reconciliation and source-authority decisions are
    intentionally outside this builder.
    """
    cutoff = _as_utc(training_as_of_utc, "training_as_of_utc")
    if not records:
        raise ValueError("records must not be empty")
    if len({row.match_id for row in records}) != len(records):
        raise ValueError("duplicate match_id values are not allowed")
    if isinstance(window, bool) or not isinstance(window, int) or window < 1:
        raise ValueError("window must be a positive integer")

    ledger = validate_result_ledger(result_versions)
    timestamped = [
        row for row in records
        if row.date_precision == "timestamp" and row.kickoff_utc is not None
    ]
    mapping = team_mapping or TeamMapping()
    final_at_cutoff: dict[str, ResultVersion] = {}
    void_count = 0
    missing_count = 0

    for fixture in timestamped:
        observed = result_as_of(
            ledger,
            match_id=fixture.match_id,
            source=fixture.source,
            as_of_utc=cutoff,
        )
        if observed is not None and observed.status == "void":
            void_count += 1
        elif observed is None or observed.status != "final":
            missing_count += 1
        else:
            final_at_cutoff[fixture.match_id] = observed

    examples: list[FeatureExample] = []
    unavailable_history_count = 0

    for target in timestamped:
        if target.match_id not in final_at_cutoff:
            continue
        target_kickoff = _as_utc(target.kickoff_utc, "kickoff_utc")
        if target_kickoff > cutoff:
            # A future fixture cannot have a legitimate settled training label.
            missing_count += 1
            continue

        history: list[MatchRecord] = []
        for historical in timestamped:
            historical_kickoff = _as_utc(historical.kickoff_utc, "kickoff_utc")
            if historical_kickoff >= target_kickoff:
                continue
            result = result_as_of(
                ledger,
                match_id=historical.match_id,
                source=historical.source,
                as_of_utc=target_kickoff,
            )
            if result is None or result.status != "final":
                unavailable_history_count += 1
                continue
            history.append(MatchRecord(
                match_id=historical.match_id,
                kickoff_utc=historical_kickoff,
                competition=historical.competition_name,
                home_team=mapping.resolve(
                    historical.home_team, provider=historical.source,
                    competition=historical.competition_id,
                ),
                away_team=mapping.resolve(
                    historical.away_team, provider=historical.source,
                    competition=historical.competition_id,
                ),
                home_goals=result.home_goals,
                away_goals=result.away_goals,
                source=historical.source,
                retrieved_at_utc=result.recorded_at_utc,
            ))

        home_name = mapping.resolve(
            target.home_team, provider=target.source, competition=target.competition_id
        )
        away_name = mapping.resolve(
            target.away_team, provider=target.source, competition=target.competition_id
        )
        features = build_team_form_features(
            history,
            home_team=home_name,
            away_team=away_name,
            kickoff_utc=target_kickoff,
            window=window,
        )
        label = final_at_cutoff[target.match_id]
        examples.append(FeatureExample(
            match_id=target.match_id,
            kickoff_utc=target_kickoff,
            competition_id=target.competition_id,
            home_team=home_name,
            away_team=away_name,
            features=features,
            target_over_2_5=(label.home_goals + label.away_goals) >= 3,
            home_goals=label.home_goals,
            away_goals=label.away_goals,
        ))

    examples.sort(key=lambda item: (item.kickoff_utc, item.match_id))
    return AvailabilityAwareDataset(
        examples=tuple(examples),
        input_fixtures=len(records),
        timestamped_fixtures=len(timestamped),
        date_only_excluded=len(records) - len(timestamped),
        missing_final_result_at_training_cutoff=missing_count,
        void_at_training_cutoff=void_count,
        historical_results_unavailable_at_kickoff=unavailable_history_count,
        training_as_of_utc=cutoff,
    )

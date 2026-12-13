"""Leakage-aware feature dataset construction from canonical v2 records.

Only verified kickoff timestamps enter this builder. Date-only rows are counted
as exclusions, never assigned synthetic times. Features for each target use
strictly earlier kickoffs and reviewed team aliases only.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Sequence

from omegaplus_engine.data.availability import ResultAvailability, validate_availability_ledger, version_visible_at
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, CanonicalResultVersion, to_feature_match_record, validate_result_versions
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


def build_v2_feature_dataset(
    records: Sequence[CanonicalMatchV2],
    *,
    team_mapping: TeamMapping | None = None,
    window: int = 5,
    availability_ledger: Sequence[ResultAvailability] | None = None,
    require_result_availability: bool = False,
    result_versions: Sequence[CanonicalResultVersion] | None = None,
) -> FeatureDataset:
    """Build one pre-match example per timestamped fixture.

    The feature history is restricted to matches with kickoff strictly before
    the target kickoff. Equal-kickoff matches are excluded from each other's
    histories because their within-time order is unknown. When an availability
    ledger is supplied, a historical result is usable only if its evidenced
    availability is at or before the target kickoff. Retrieval timestamps are
    never used as a substitute. Strict mode requires a ledger.

    When multiple ledger versions exist, result_versions must provide the
    score snapshot for each version. This prevents a corrected final score
    from being substituted into a forecast made before that correction.
    Alias resolution is scoped by provider and competition.
    """
    if not records:
        raise ValueError("records must not be empty")
    if require_result_availability and availability_ledger is None:
        raise ValueError("strict result-availability mode requires availability_ledger")
    if len({row.match_id for row in records}) != len(records):
        raise ValueError("duplicate match_id values are not allowed")
    if isinstance(window, bool) or not isinstance(window, int) or window < 1:
        raise ValueError("window must be a positive integer")

    ledger_by_match: dict[str, list[ResultAvailability]] = {}
    score_versions = validate_result_versions(result_versions or ())
    if availability_ledger is not None:
        ledger_rows = validate_availability_ledger(availability_ledger)
        for ledger_row in ledger_rows:
            ledger_by_match.setdefault(ledger_row.match_id, []).append(ledger_row)
        ledger_keys = {
            (row.match_id, row.version_id)
            for rows_for_match in ledger_by_match.values()
            for row in rows_for_match
        }
        orphaned_scores = set(score_versions) - ledger_keys
        if orphaned_scores:
            raise ValueError(
                f"score snapshots have no matching availability entries: {sorted(orphaned_scores)}"
            )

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
    for source, target, home_name, away_name in normalized:
        history = []
        for historical_source, historical, _, _ in normalized:
            if historical.kickoff_utc >= target.kickoff_utc:
                continue
            if availability_ledger is not None:
                visible = version_visible_at(
                    ledger_by_match.get(historical.match_id, ()),
                    match_id=historical.match_id,
                    cutoff_utc=target.kickoff_utc,
                )
                if visible is None:
                    continue
                score_snapshot = score_versions.get((historical.match_id, visible.version_id))
                if score_snapshot is not None:
                    historical_home_goals = score_snapshot.home_goals
                    historical_away_goals = score_snapshot.away_goals
                elif require_result_availability:
                    raise ValueError(
                        f"strict result-availability mode requires an exact score snapshot "
                        f"for visible result version {historical.match_id!r}/{visible.version_id!r}"
                    )
                elif len(ledger_by_match.get(historical.match_id, ())) > 1:
                    raise ValueError(
                        f"missing score snapshot for visible result version "
                        f"{historical.match_id!r}/{visible.version_id!r}"
                    )
                else:
                    historical_home_goals = historical.home_goals
                    historical_away_goals = historical.away_goals
            else:
                historical_home_goals = historical.home_goals
                historical_away_goals = historical.away_goals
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
                home_goals=historical_home_goals,
                away_goals=historical_away_goals,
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
    )

"""Fixed-origin Over 2.5 forecast generation with result-availability-safe fitting.

This module creates forecasts; walk_forward.evaluate_over25_walk_forward
scores them against separately supplied, independently settled outcomes.
Each evaluation window receives one model fitted immediately before its start.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Sequence

from omegaplus_engine.data.availability_dataset import build_available_training_history
from omegaplus_engine.data.result_versions import ResultVersion
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.team_mapping import TeamMapping
from omegaplus_engine.models.available_training import fit_available_expected_goals_model
from omegaplus_engine.models.poisson import poisson_goal_model
from omegaplus_engine.validation.walk_forward import (
    EvaluationWindow,
    Over25Forecast,
)

@dataclass(frozen=True, slots=True)
class WindowForecastAudit:
    window_start_utc: datetime
    window_end_utc: datetime
    model_fit_cutoff_utc: datetime
    candidate_fixtures: int
    forecast_count: int
    training_rows: int
    date_only_training_excluded: int
    future_training_excluded: int
    unsettled_training_excluded: int
    void_training_excluded: int
    status: str


@dataclass(frozen=True, slots=True)
class Over25ForecastRun:
    forecasts: tuple[Over25Forecast, ...]
    windows: tuple[WindowForecastAudit, ...]


def _utc(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def generate_over25_walk_forward_forecasts(
    records: Sequence[CanonicalMatchV2],
    result_versions: Sequence[ResultVersion],
    windows: Sequence[EvaluationWindow],
    *,
    minimum_training_rows: int = 30,
    prior_strength: float = 8.0,
    team_mapping: TeamMapping | None = None,
) -> Over25ForecastRun:
    """Fit once per window and generate pre-match Over 2.5 forecasts.

    Training labels are taken only from final ledger revisions recorded before
    the window starts. The canonical score columns are never used as labels.
    The fit cutoff is one microsecond before the window start; forecasts are
    timestamped at the window start, making the temporal ordering explicit.

    This is a fixed-origin evaluation: the model is not refitted inside a
    window. Date-only fixtures are excluded because their kickoff ordering is
    not known. Outcomes are intentionally not built here; callers must supply
    separately settled outcomes to the evaluator.
    """
    if not records:
        raise ValueError("records must not be empty")
    if not windows:
        raise ValueError("windows must not be empty")
    if len({row.match_id for row in records}) != len(records):
        raise ValueError("duplicate canonical match_id values are not allowed")
    if isinstance(minimum_training_rows, bool) or not isinstance(minimum_training_rows, int) or minimum_training_rows < 1:
        raise ValueError("minimum_training_rows must be a positive integer")

    normalized = sorted(
        ((_utc(window.start_utc, "window start_utc"),
          _utc(window.end_utc, "window end_utc")) for window in windows),
        key=lambda pair: pair[0],
    )
    for index, (start, end) in enumerate(normalized):
        if start >= end:
            raise ValueError("evaluation windows must have start before end")
        if index and start < normalized[index - 1][1]:
            raise ValueError("evaluation windows must not overlap")

    mapping = team_mapping or TeamMapping()
    timestamped = [
        row for row in records
        if row.date_precision == "timestamp" and row.kickoff_utc is not None
    ]
    forecasts: list[Over25Forecast] = []
    audits: list[WindowForecastAudit] = []

    for start, end in normalized:
        fit_cutoff = start - timedelta(microseconds=1)
        history = build_available_training_history(
            records, result_versions,
            training_as_of_utc=fit_cutoff,
            team_mapping=mapping,
        )
        candidates = [
            row for row in timestamped
            if start <= _utc(row.kickoff_utc, "kickoff_utc") < end
        ]
        if len(history.records) < minimum_training_rows:
            audits.append(WindowForecastAudit(
                window_start_utc=start,
                window_end_utc=end,
                model_fit_cutoff_utc=fit_cutoff,
                candidate_fixtures=len(candidates),
                forecast_count=0,
                training_rows=len(history.records),
                date_only_training_excluded=history.date_only_excluded,
                future_training_excluded=history.future_fixtures_excluded,
                unsettled_training_excluded=history.missing_or_provisional_excluded,
                void_training_excluded=history.void_excluded,
                status="insufficient_training_history",
            ))
            continue

        fitted = fit_available_expected_goals_model(
            records, result_versions,
            fit_cutoff_utc=fit_cutoff,
            prior_strength=prior_strength,
            team_mapping=mapping,
        )
        generated = 0
        for fixture in candidates:
            home = mapping.resolve(
                fixture.home_team, provider=fixture.source,
                competition=fixture.competition_id,
            )
            away = mapping.resolve(
                fixture.away_team, provider=fixture.source,
                competition=fixture.competition_id,
            )
            expected = fitted.model.predict(
                home_team=home,
                away_team=away,
                competition=fixture.competition_name,
            )
            market = poisson_goal_model(
                expected["home_expected_goals"],
                expected["away_expected_goals"],
            )
            forecasts.append(Over25Forecast(
                match_id=fixture.match_id,
                kickoff_utc=_utc(fixture.kickoff_utc, "kickoff_utc"),
                forecast_generated_at_utc=start,
                model_fit_cutoff_utc=fit_cutoff,
                probability=market["probabilities"]["over_2_5"],
            ))
            generated += 1

        audits.append(WindowForecastAudit(
            window_start_utc=start,
            window_end_utc=end,
            model_fit_cutoff_utc=fit_cutoff,
            candidate_fixtures=len(candidates),
            forecast_count=generated,
            training_rows=fitted.model.training_rows,
            date_only_training_excluded=fitted.history.date_only_excluded,
            future_training_excluded=fitted.history.future_fixtures_excluded,
            unsettled_training_excluded=fitted.history.missing_or_provisional_excluded,
            void_training_excluded=fitted.history.void_excluded,
            status="forecasted" if generated else "no_timestamped_fixtures",
        ))

    forecasts.sort(key=lambda row: (row.kickoff_utc, row.match_id))
    return Over25ForecastRun(tuple(forecasts), tuple(audits))

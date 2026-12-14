"""Auditable rolling-origin evaluation for Over 2.5 probability forecasts.

This module scores frozen forecasts. It does not train models or create
predictions; callers must persist the model-fit cutoff and forecast timestamp.
The historical base-rate comparator uses only labels available before each
evaluation window begins.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Sequence

from omegaplus_engine.validation.metrics import binary_classification_metrics
from omegaplus_engine.data.feature_dataset import FeatureDataset, build_v2_feature_dataset
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2
from omegaplus_engine.data.team_mapping import TeamMapping


def _utc(value: datetime, field: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


@dataclass(frozen=True, slots=True)
class HistoricalOver25Outcome:
    match_id: str
    kickoff_utc: datetime
    result_available_at_utc: datetime
    over_2_5: bool


@dataclass(frozen=True, slots=True)
class Over25Forecast:
    match_id: str
    kickoff_utc: datetime
    forecast_generated_at_utc: datetime
    model_fit_cutoff_utc: datetime
    probability: float


@dataclass(frozen=True, slots=True)
class WalkForwardInputs:
    """Licence-gated features paired with their timestamped evaluation labels."""

    feature_dataset: FeatureDataset
    outcomes: tuple[HistoricalOver25Outcome, ...]


def build_v2_walk_forward_inputs(
    records: Sequence[CanonicalMatchV2],
    *,
    approved_training_licences: Sequence[str],
    team_mapping: TeamMapping | None = None,
    feature_window: int = 5,
) -> WalkForwardInputs:
    """Build walk-forward features and labels from the same approved v2 rows.

    This adapter deliberately delegates row eligibility, licence filtering,
    date-precision handling, and feature-history availability cutoffs to the
    canonical feature-dataset builder. It then derives evaluation labels only
    for examples emitted by that builder, preserving each source row's result
    retrieval timestamp. No unapproved or date-only row can enter this pair.
    """
    dataset = build_v2_feature_dataset(
        records,
        team_mapping=team_mapping,
        approved_training_licences=approved_training_licences,
        window=feature_window,
    )
    source_by_id = {row.match_id: row for row in records}
    outcomes = []
    for example in dataset.examples:
        source = source_by_id[example.match_id]
        if source.kickoff_utc is None or source.date_precision != "timestamp":
            raise ValueError(f"walk-forward example {example.match_id} lacks a verified kickoff")
        kickoff = _utc(source.kickoff_utc, "source kickoff_utc")
        available = _utc(source.retrieved_at_utc, "source retrieved_at_utc")
        if available < kickoff:
            raise ValueError(
                f"walk-forward outcome {example.match_id} is marked available before kickoff"
            )
        outcomes.append(HistoricalOver25Outcome(
            match_id=source.match_id,
            kickoff_utc=kickoff,
            result_available_at_utc=available,
            over_2_5=source.over_2_5,
        ))
    if len(outcomes) != len(dataset.examples):
        raise ValueError("walk-forward outcomes do not match eligible feature examples")
    return WalkForwardInputs(feature_dataset=dataset, outcomes=tuple(outcomes))


@dataclass(frozen=True, slots=True)
class EvaluationWindow:
    start_utc: datetime
    end_utc: datetime


def evaluate_over25_walk_forward(
    outcomes: Sequence[HistoricalOver25Outcome],
    forecasts: Sequence[Over25Forecast],
    windows: Sequence[EvaluationWindow],
    *,
    minimum_history: int = 100,
    minimum_evaluation: int = 30,
) -> dict:
    """Compare model forecasts with an availability-safe rolling base rate.

    Each window's baseline rate is calculated from earlier fixtures whose
    final outcomes were already available strictly before the window start.
    Forecasts must have been generated no later than kickoff and fitted using
    data cut off strictly before the window start. Unmatched outcomes are
    reported rather than silently discarded.
    """
    if not outcomes or not windows:
        raise ValueError("outcomes and windows must not be empty")
    for name, value in (("minimum_history", minimum_history),
                        ("minimum_evaluation", minimum_evaluation)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")

    outcome_by_id: dict[str, HistoricalOver25Outcome] = {}
    for row in outcomes:
        if not row.match_id or row.match_id in outcome_by_id:
            raise ValueError("outcome match_id values must be unique and non-empty")
        outcome_kickoff = _utc(row.kickoff_utc, "outcome kickoff_utc")
        result_available = _utc(row.result_available_at_utc, "result_available_at_utc")
        if result_available < outcome_kickoff:
            raise ValueError(
                f"outcome {row.match_id} is marked available before its kickoff"
            )
        if not isinstance(row.over_2_5, bool):
            raise ValueError("over_2_5 outcomes must be boolean")
        outcome_by_id[row.match_id] = row

    forecast_by_id: dict[str, Over25Forecast] = {}
    for row in forecasts:
        if not row.match_id or row.match_id in forecast_by_id:
            raise ValueError("forecast match_id values must be unique and non-empty")
        kickoff = _utc(row.kickoff_utc, "forecast kickoff_utc")
        generated = _utc(row.forecast_generated_at_utc, "forecast_generated_at_utc")
        fit_cutoff = _utc(row.model_fit_cutoff_utc, "model_fit_cutoff_utc")
        if generated > kickoff:
            raise ValueError(f"forecast {row.match_id} was generated after kickoff")
        if fit_cutoff > generated:
            raise ValueError(
                f"forecast {row.match_id} was generated before its declared model-fit cutoff"
            )
        if fit_cutoff >= kickoff:
            raise ValueError(f"forecast {row.match_id} has a non-pre-match fit cutoff")
        if isinstance(row.probability, bool):
            raise ValueError("forecast probabilities must be finite values in [0, 1]")
        try:
            probability = float(row.probability)
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError("forecast probabilities must be finite values in [0, 1]") from exc
        if not 0.0 <= probability <= 1.0 or probability != probability or probability in (float("inf"), float("-inf")):
            raise ValueError("forecast probabilities must be finite values in [0, 1]")
        if row.match_id not in outcome_by_id:
            raise ValueError(f"forecast {row.match_id} has no matching outcome")
        outcome = outcome_by_id[row.match_id]
        if _utc(outcome.kickoff_utc, "outcome kickoff_utc") != kickoff:
            raise ValueError(f"forecast kickoff does not match outcome for {row.match_id}")
        forecast_by_id[row.match_id] = row

    normalized_windows = sorted(
        ((_utc(w.start_utc, "window start_utc"), _utc(w.end_utc, "window end_utc"))
         for w in windows),
        key=lambda item: item[0],
    )
    for index, (start, end) in enumerate(normalized_windows):
        if start >= end:
            raise ValueError("evaluation windows must have start before end")
        if index and start < normalized_windows[index - 1][1]:
            raise ValueError("evaluation windows must not overlap")

    reports = []
    for start, end in normalized_windows:
        history = [
            row for row in outcome_by_id.values()
            if _utc(row.kickoff_utc, "outcome kickoff_utc") < start
            and _utc(row.result_available_at_utc, "result_available_at_utc") < start
        ]
        test_rows = [
            row for row in outcome_by_id.values()
            if start <= _utc(row.kickoff_utc, "outcome kickoff_utc") < end
        ]
        scored = []
        missing_forecasts = 0
        invalid_temporal_forecasts = 0
        for outcome in test_rows:
            forecast = forecast_by_id.get(outcome.match_id)
            if forecast is None:
                missing_forecasts += 1
                continue
            if _utc(forecast.model_fit_cutoff_utc, "model_fit_cutoff_utc") >= start:
                invalid_temporal_forecasts += 1
                continue
            scored.append((int(outcome.over_2_5), float(forecast.probability)))

        report = {
            "window_start_utc": start.isoformat(),
            "window_end_utc": end.isoformat(),
            "historical_baseline_rows": len(history),
            "evaluation_fixtures": len(test_rows),
            "scored_forecasts": len(scored),
            "missing_forecasts": missing_forecasts,
            "forecasts_with_late_fit_cutoff": invalid_temporal_forecasts,
            "status": "scored",
        }
        if len(history) < minimum_history:
            report["status"] = "insufficient_history"
        elif len(scored) < minimum_evaluation:
            report["status"] = "insufficient_evaluation_sample"
        else:
            baseline_probability = sum(row.over_2_5 for row in history) / len(history)
            labels = [label for label, _ in scored]
            model_probabilities = [probability for _, probability in scored]
            baseline_probabilities = [baseline_probability] * len(scored)
            model_metrics = binary_classification_metrics(labels, model_probabilities)
            baseline_metrics = binary_classification_metrics(labels, baseline_probabilities)
            report.update({
                "historical_over_2_5_rate": baseline_probability,
                "model_metrics": model_metrics,
                "base_rate_metrics": baseline_metrics,
                "model_minus_baseline_brier": (
                    model_metrics["brier_score"] - baseline_metrics["brier_score"]
                ),
            })
        reports.append(report)

    return {
        "market": "over_2_5_goals",
        "evaluation_method": "rolling_origin_availability_aware",
        "window_count": len(reports),
        "windows": reports,
        "limitations": [
            "Forecast provenance and feature correctness must be audited separately.",
            "This evaluator does not fit models or establish provider data completeness.",
            "Do not pool windows with different coverage without reporting their sample sizes.",
        ],
    }

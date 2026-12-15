"""Competition/season-stratified reporting for market walk-forward evaluation.

This layer partitions observations before scoring. It never pools competitions,
seasons, or markets; undersized strata retain explicit insufficient statuses.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from omegaplus_engine.validation.market_walk_forward import evaluate_market_walk_forward


def evaluate_market_by_competition_season(
    market_id: str,
    outcomes: Sequence[Mapping[str, Any]],
    forecasts: Sequence[Mapping[str, Any]],
    windows: Sequence[Mapping[str, str]],
    *,
    minimum_history: int = 100,
    minimum_evaluation: int = 30,
    calibration_bins: int = 10,
) -> dict[str, Any]:
    """Evaluate one market independently for each competition_id/season_id.

    Outcome rows must additionally contain non-empty competition_id and
    season_id. Forecast rows are joined by match_id and inherit that verified
    grouping from the corresponding outcome; callers cannot override it.
    """
    if not isinstance(outcomes, Sequence) or isinstance(outcomes, (str, bytes)) or not outcomes:
        raise ValueError("outcomes must be a non-empty sequence")
    if not isinstance(forecasts, Sequence) or isinstance(forecasts, (str, bytes)):
        raise ValueError("forecasts must be a sequence")

    groups: dict[tuple[str, str], list[Mapping[str, Any]]] = {}
    all_match_ids: set[str] = set()
    for index, row in enumerate(outcomes):
        if not isinstance(row, Mapping):
            raise ValueError(f"outcomes[{index}] must be an object")
        match_id = row.get("match_id")
        competition_id = row.get("competition_id")
        season_id = row.get("season_id")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in all_match_ids:
            raise ValueError("outcome match_id values must be globally unique and non-empty")
        all_match_ids.add(match_id)
        if not isinstance(competition_id, str) or not competition_id.strip():
            raise ValueError(f"outcomes[{index}].competition_id must be a non-empty string")
        if not isinstance(season_id, str) or not season_id.strip():
            raise ValueError(f"outcomes[{index}].season_id must be a non-empty string")
        groups.setdefault((competition_id, season_id), []).append(row)

    forecast_by_id: dict[str, Mapping[str, Any]] = {}
    for index, row in enumerate(forecasts):
        if not isinstance(row, Mapping):
            raise ValueError(f"forecasts[{index}] must be an object")
        match_id = row.get("match_id")
        if not isinstance(match_id, str) or not match_id.strip() or match_id in forecast_by_id:
            raise ValueError("forecast match_id values must be globally unique and non-empty")
        forecast_by_id[match_id] = row
    unknown_forecasts = set(forecast_by_id) - all_match_ids
    if unknown_forecasts:
        raise ValueError(f"forecasts contain unknown match_ids: {sorted(unknown_forecasts)}")

    reports = []
    for (competition_id, season_id), rows in sorted(groups.items()):
        ids = {row["match_id"] for row in rows}
        group_forecasts = [row for match_id, row in forecast_by_id.items() if match_id in ids]
        report = evaluate_market_walk_forward(
            market_id,
            rows,
            group_forecasts,
            windows,
            minimum_history=minimum_history,
            minimum_evaluation=minimum_evaluation,
            calibration_bins=calibration_bins,
        )
        reports.append({
            "competition_id": competition_id,
            "season_id": season_id,
            "observed_outcomes": len(rows),
            "forecast_records": len(group_forecasts),
            **report,
        })

    return {
        "market_id": market_id,
        "grouping": ["competition_id", "season_id"],
        "group_count": len(reports),
        "groups": reports,
        "markets_pooled": False,
        "competitions_pooled": False,
        "seasons_pooled": False,
        "promotion_eligible": False,
        "limitations": [
            "Stratum coverage reflects supplied records only, not competition completeness.",
            "Insufficient strata remain visible and must not be interpreted as passing.",
            "Grouping metadata is descriptive and is not a model feature or training signal.",
            "Each stratum is evaluated independently using availability-aware historical baselines.",
        ],
    }

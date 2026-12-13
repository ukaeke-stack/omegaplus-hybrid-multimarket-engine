"""Evaluate archived Dixon-Coles forecasts across scoreline-derived markets.

Rho is fitted only on forecast/result pairs available before the calibration
cutoff. Test forecasts must be archived before their fixture kickoff. This
module does not create forecasts, infer missing data, or approve markets.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.models.dixon_coles import dixon_coles_score_model
from omegaplus_engine.models.dixon_coles_rho import HistoricalGoalForecast, fit_dixon_coles_rho
from omegaplus_engine.validation.metrics import binary_classification_metrics, multiclass_metrics
from omegaplus_engine.validation.scoreline_markets import scoreline_market_probabilities

_SCORE_OUTCOMES = tuple(
    f"{home}-{away}" for home in range(5) for away in range(5)
) + ("other",)


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def evaluate_archived_scoreline_forecasts(
    forecasts: Sequence[HistoricalGoalForecast],
    results: Sequence[MatchRecord],
    *,
    calibration_end_utc: datetime,
    test_start_utc: datetime,
    test_end_utc: datetime,
    minimum_rho_history: int = 50,
) -> dict:
    """Fit rho on a chronological calibration block and score later archived forecasts.

    Only markets derivable from the archived expected-goals scoreline model are
    included. Corners, cards, half-time, and Asian handicap are outside scope.
    """
    calibration_end = _utc(calibration_end_utc, "calibration_end_utc")
    test_start = _utc(test_start_utc, "test_start_utc")
    test_end = _utc(test_end_utc, "test_end_utc")
    if not calibration_end < test_start < test_end:
        raise ValueError("require calibration_end_utc < test_start_utc < test_end_utc")
    if not forecasts or not results:
        raise ValueError("forecasts and results must not be empty")
    if len({f.match_id for f in forecasts}) != len(forecasts):
        raise ValueError("forecast match IDs must be unique")
    if len({r.match_id for r in results}) != len(results):
        raise ValueError("result match IDs must be unique")

    result_by_id = {row.match_id: row for row in results}
    forecast_by_id = {row.match_id: row for row in forecasts}
    if set(forecast_by_id) != set(result_by_id):
        raise ValueError("every archived forecast and supplied result must have a paired record")

    calibration_forecasts = []
    for forecast in forecasts:
        row = result_by_id[forecast.match_id]
        kickoff = _utc(row.kickoff_utc, "result kickoff_utc")
        retrieved = _utc(row.retrieved_at_utc, "result retrieved_at_utc")
        generated = _utc(forecast.forecast_generated_at_utc, "forecast generation")
        model_cutoff = _utc(forecast.model_fit_cutoff_utc, "forecast model fit cutoff")
        archive_retrieved_value = forecast.archive_retrieved_at_utc
        if (not isinstance(forecast.source, str) or not forecast.source.strip()
                or not isinstance(forecast.source_record_id, str) or not forecast.source_record_id.strip()):
            raise ValueError(f"forecast {forecast.match_id} is missing source provenance")
        if archive_retrieved_value is None:
            raise ValueError(f"forecast {forecast.match_id} is missing archive retrieval provenance")
        archive_retrieved = _utc(archive_retrieved_value, "forecast archive retrieval")
        if not model_cutoff <= generated < kickoff:
            raise ValueError(f"forecast {forecast.match_id} was not generated point-in-time before kickoff")
        if archive_retrieved < generated or archive_retrieved >= kickoff:
            raise ValueError(
                f"forecast {forecast.match_id} archive retrieval must be at or after generation and before kickoff"
            )
        if retrieved < kickoff:
            raise ValueError(f"result {forecast.match_id} was retrieved before kickoff")
        if (kickoff < calibration_end and retrieved < calibration_end
                and archive_retrieved < calibration_end):
            calibration_forecasts.append(forecast)

    rho = fit_dixon_coles_rho(
        calibration_forecasts,
        results,
        fit_cutoff_utc=calibration_end,
        minimum_matches=minimum_rho_history,
    )

    test_rows = []
    for forecast in forecasts:
        row = result_by_id[forecast.match_id]
        kickoff = _utc(row.kickoff_utc, "result kickoff_utc")
        if test_start <= kickoff < test_end:
            generated = _utc(forecast.forecast_generated_at_utc, "forecast generation")
            if generated >= kickoff:
                raise ValueError(f"test forecast {forecast.match_id} was not archived before kickoff")
            test_rows.append((forecast, row))
    test_rows.sort(key=lambda item: (_utc(item[1].kickoff_utc, "kickoff"), item[1].match_id))
    if not test_rows:
        raise ValueError("no archived forecasts with paired results exist in the test period")

    market_predictions: dict[str, list] = {
        "match_result_1x2": [],
        "correct_score": [],
    }
    market_labels: dict[str, list] = {
        "match_result_1x2": [],
        "correct_score": [],
    }
    binary_specs = {
        "over_0_5": ("total_over_0_5", lambda row: int(row.home_goals + row.away_goals > 0)),
        "over_1_5": ("total_over_1_5", lambda row: int(row.home_goals + row.away_goals > 1)),
        "over_2_5": ("total_over_2_5", lambda row: int(row.home_goals + row.away_goals > 2)),
        "over_3_5": ("total_over_3_5", lambda row: int(row.home_goals + row.away_goals > 3)),
        "over_4_5": ("total_over_4_5", lambda row: int(row.home_goals + row.away_goals > 4)),
        "under_0_5": ("total_under_0_5", lambda row: int(row.home_goals + row.away_goals < 1)),
        "under_1_5": ("total_under_1_5", lambda row: int(row.home_goals + row.away_goals < 2)),
        "under_2_5": ("total_under_2_5", lambda row: int(row.home_goals + row.away_goals < 3)),
        "under_3_5": ("total_under_3_5", lambda row: int(row.home_goals + row.away_goals < 4)),
        "under_4_5": ("total_under_4_5", lambda row: int(row.home_goals + row.away_goals < 5)),
        "btts_yes": ("both_teams_to_score_yes", lambda row: int(row.home_goals > 0 and row.away_goals > 0)),
        "btts_no": ("both_teams_to_score_no", lambda row: int(row.home_goals == 0 or row.away_goals == 0)),
        "double_chance_home_or_draw": ("double_chance_home_or_draw", lambda row: int(row.home_goals >= row.away_goals)),
        "double_chance_draw_or_away": ("double_chance_draw_or_away", lambda row: int(row.home_goals <= row.away_goals)),
        "double_chance_home_or_away": ("double_chance_home_or_away", lambda row: int(row.home_goals != row.away_goals)),
        "home_team_over_0_5": ("home_team_over_0_5", lambda row: int(row.home_goals > 0)),
        "home_team_over_1_5": ("home_team_over_1_5", lambda row: int(row.home_goals > 1)),
        "home_team_over_2_5": ("home_team_over_2_5", lambda row: int(row.home_goals > 2)),
        "home_team_under_0_5": ("home_team_under_0_5", lambda row: int(row.home_goals < 1)),
        "home_team_under_1_5": ("home_team_under_1_5", lambda row: int(row.home_goals < 2)),
        "home_team_under_2_5": ("home_team_under_2_5", lambda row: int(row.home_goals < 3)),
        "away_team_over_0_5": ("away_team_over_0_5", lambda row: int(row.away_goals > 0)),
        "away_team_over_1_5": ("away_team_over_1_5", lambda row: int(row.away_goals > 1)),
        "away_team_over_2_5": ("away_team_over_2_5", lambda row: int(row.away_goals > 2)),
        "away_team_under_0_5": ("away_team_under_0_5", lambda row: int(row.away_goals < 1)),
        "away_team_under_1_5": ("away_team_under_1_5", lambda row: int(row.away_goals < 2)),
        "away_team_under_2_5": ("away_team_under_2_5", lambda row: int(row.away_goals < 3)),
    }
    for name in binary_specs:
        market_predictions[name] = []
        market_labels[name] = []

    for forecast, row in test_rows:
        generated = _utc(forecast.forecast_generated_at_utc, "forecast generation")
        model_cutoff = _utc(forecast.model_fit_cutoff_utc, "forecast model fit cutoff")
        if model_cutoff > generated or generated >= _utc(row.kickoff_utc, "kickoff"):
            raise ValueError(f"test forecast {forecast.match_id} violates point-in-time provenance")
        score = dixon_coles_score_model(
            forecast.home_expected_goals,
            forecast.away_expected_goals,
            rho=rho["rho"],
            max_reported_goals=4,
        )
        markets = scoreline_market_probabilities(score["score_matrix"], correct_score_max_goals=4)
        probabilities = markets["probabilities"]
        if row.home_goals > row.away_goals:
            result_label = 0
        elif row.home_goals == row.away_goals:
            result_label = 1
        else:
            result_label = 2
        market_predictions["match_result_1x2"].append([
            probabilities["home_win"], probabilities["draw"], probabilities["away_win"]
        ])
        market_labels["match_result_1x2"].append(result_label)

        correct_key = f"{row.home_goals}-{row.away_goals}" if row.home_goals <= 4 and row.away_goals <= 4 else "other"
        market_predictions["correct_score"].append([markets["correct_score"][key] for key in _SCORE_OUTCOMES])
        market_labels["correct_score"].append(_SCORE_OUTCOMES.index(correct_key))

        for name, (probability_key, outcome_fn) in binary_specs.items():
            market_predictions[name].append(probabilities[probability_key])
            market_labels[name].append(outcome_fn(row))

    reports = {}
    for name, probabilities in market_predictions.items():
        if name in {"match_result_1x2", "correct_score"}:
            definition_id = name
        elif name.startswith("double_chance_"):
            definition_id = "double_chance"
        elif name in {"btts_yes", "btts_no"}:
            definition_id = "both_teams_to_score"
        elif name.startswith("under_"):
            definition_id = name.replace("under_", "over_")
        elif name.startswith("home_team_") or name.startswith("away_team_"):
            side = name.split("_", 1)[0]
            selection, line = name[len(side + "_team_"):].split("_", 1)
            definition_id = f"{side}_team_over_{line}"
        else:
            definition_id = name
        try:
            definition = get_market(definition_id)
            lifecycle = definition.status
        except KeyError:
            lifecycle = "not_catalogued_as_standalone_contract"
        if name in {"match_result_1x2", "correct_score"}:
            metrics = multiclass_metrics(market_labels[name], probabilities)
        else:
            metrics = binary_classification_metrics(market_labels[name], probabilities)
        reports[name] = {
            "market_lifecycle": lifecycle,
            "metrics": metrics,
        }

    return {
        "model": "dixon_coles_low_score_adjusted",
        "rho": rho,
        "calibration_period": {
            "end_exclusive_utc": calibration_end.isoformat(),
            "eligible_forecast_result_pairs": rho["training_matches"],
        },
        "test_period": {
            "start_inclusive_utc": test_start.isoformat(),
            "end_exclusive_utc": test_end.isoformat(),
            "scored_fixtures": len(test_rows),
        },
        "markets": reports,
        "scope": {
            "included": ["1X2", "double chance (each selection scored as its own binary event)", "over/under total-goal lines", "BTTS yes/no", "home/away team over/under totals", "correct score"],
            "excluded": ["corners", "cards", "half-time markets", "Asian handicap"],
            "limitations": [
                "Forecast archives and result retrieval timestamps are caller-supplied provenance.",
                "This evaluator does not independently verify source authenticity or feature availability.",
                "Market lifecycle status is not upgraded by evaluation.",
                "No betting profitability, edge, or live-use approval is inferred.",
            ],
        },
    }

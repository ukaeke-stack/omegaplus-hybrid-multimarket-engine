"""Rolling-origin comparison of goal models with optional Dixon-Coles correction.

All models are evaluated on identical held-out fixtures. Dixon-Coles rho is
available only when archived pre-match expected-goals forecasts are supplied.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Sequence

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.models.dixon_coles import dixon_coles_score_model
from omegaplus_engine.models.dixon_coles_rho import (
    HistoricalGoalForecast,
    fit_dixon_coles_rho,
)
from omegaplus_engine.models.expected_goals import fit_expected_goals_model
from omegaplus_engine.models.poisson import poisson_goal_model
from omegaplus_engine.models.time_decay import fit_time_weighted_expected_goals_model
from omegaplus_engine.validation.metrics import binary_classification_metrics, multiclass_metrics
from omegaplus_engine.validation.scoreline_markets import independent_poisson_score_matrix, scoreline_market_probabilities
from omegaplus_engine.validation.one_x_two_walk_forward import EvaluationWindow


def _utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be timezone-aware")
    return value.astimezone(timezone.utc)


def _outcome(row: MatchRecord) -> int:
    if row.home_goals > row.away_goals:
        return 0
    if row.home_goals == row.away_goals:
        return 1
    return 2


def evaluate_goal_models_walk_forward(
    records: Sequence[MatchRecord],
    windows: Sequence[EvaluationWindow],
    *,
    half_life_days: float = 180.0,
    prior_strength: float = 8.0,
    minimum_history: int = 100,
    minimum_evaluation: int = 30,
    historical_goal_forecasts: Sequence[HistoricalGoalForecast] = (),
    minimum_rho_history: int = 50,
) -> dict:
    """Compare unweighted and time-decayed rates, plus Dixon-Coles when eligible.

    HistoricalGoalForecast entries must be genuine archived forecasts generated
    before their own fixtures. At each window boundary rho is re-estimated using
    only forecast/result pairs available before that boundary.
    """
    if not records or not windows:
        raise ValueError("records and windows must not be empty")
    for name, value in (("minimum_history", minimum_history),
                        ("minimum_evaluation", minimum_evaluation),
                        ("minimum_rho_history", minimum_rho_history)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")

    by_id: dict[str, MatchRecord] = {}
    for row in records:
        if not isinstance(row.match_id, str) or not row.match_id.strip() or row.match_id in by_id:
            raise ValueError("match_id values must be unique and non-empty")
        kickoff = _utc(row.kickoff_utc, "kickoff_utc")
        retrieved = _utc(row.retrieved_at_utc, "retrieved_at_utc")
        if retrieved < kickoff:
            raise ValueError(f"match {row.match_id} has result retrieval before kickoff")
        if (isinstance(row.home_goals, bool) or isinstance(row.away_goals, bool)
                or not isinstance(row.home_goals, int) or not isinstance(row.away_goals, int)
                or row.home_goals < 0 or row.away_goals < 0):
            raise ValueError(f"match {row.match_id} has invalid goals")
        if not all(isinstance(v, str) and v.strip() for v in
                   (row.competition, row.home_team, row.away_team)):
            raise ValueError(f"match {row.match_id} has missing team or competition")
        by_id[row.match_id] = row

    normalized = sorted(
        ((_utc(w.start_utc, "window start_utc"), _utc(w.end_utc, "window end_utc"))
         for w in windows), key=lambda item: item[0]
    )
    for index, (start, end) in enumerate(normalized):
        if start >= end:
            raise ValueError("evaluation windows must have start before end")
        if index and start < normalized[index - 1][1]:
            raise ValueError("evaluation windows must not overlap")

    reports = []
    for start, end in normalized:
        history = [
            row for row in records
            if _utc(row.kickoff_utc, "kickoff_utc") < start
            and _utc(row.retrieved_at_utc, "retrieved_at_utc") < start
        ]
        evaluation = [
            row for row in records
            if start <= _utc(row.kickoff_utc, "kickoff_utc") < end
        ]
        report = {
            "window_start_utc": start.isoformat(),
            "window_end_utc": end.isoformat(),
            "available_training_rows": len(history),
            "evaluation_fixtures": len(evaluation),
            "status": "scored",
        }
        if len(history) < minimum_history:
            report["status"] = "insufficient_history"
        elif len(evaluation) < minimum_evaluation:
            report["status"] = "insufficient_evaluation_sample"
        else:
            unweighted = fit_expected_goals_model(
                records, fit_cutoff_utc=start, prior_strength=prior_strength
            )
            weighted = fit_time_weighted_expected_goals_model(
                records, fit_cutoff_utc=start, half_life_days=half_life_days,
                prior_strength=prior_strength,
            )
            model_names = ["unweighted", "time_decayed"]
            models = {"unweighted": unweighted, "time_decayed": weighted}
            rho_fit = None
            rho_error = None
            if historical_goal_forecasts:
                try:
                    rho_fit = fit_dixon_coles_rho(
                        historical_goal_forecasts, records,
                        fit_cutoff_utc=start, minimum_matches=minimum_rho_history,
                    )
                    model_names.append("dixon_coles")
                except ValueError as exc:
                    rho_error = str(exc)

            labels_1x2, probs_1x2 = [], {name: [] for name in model_names}
            labels_o25, probs_o25 = [], {name: [] for name in model_names}
            labels_btts, probs_btts = [], {name: [] for name in model_names}
            scoreline_predictions = {name: [] for name in model_names}
            scoreline_labels = []
            for fixture in evaluation:
                labels_1x2.append(_outcome(fixture))
                labels_o25.append(int(fixture.over_2_5))
                labels_btts.append(int(fixture.home_goals > 0 and fixture.away_goals > 0))
                scoreline_labels.append(
                    f"{fixture.home_goals}-{fixture.away_goals}"
                    if fixture.home_goals <= 4 and fixture.away_goals <= 4 else "other"
                )
                for name in ("unweighted", "time_decayed"):
                    rates = models[name].predict(
                        home_team=fixture.home_team,
                        away_team=fixture.away_team,
                        competition=fixture.competition,
                    )
                    score_matrix = independent_poisson_score_matrix(
                        rates["home_expected_goals"], rates["away_expected_goals"]
                    )
                    score_markets = scoreline_market_probabilities(score_matrix)
                    market = score_markets["probabilities"]
                    scoreline_predictions[name].append(score_markets)
                    probs_1x2[name].append([
                        market["home_win"], market["draw"], market["away_win"]
                    ])
                    probs_o25[name].append(market["total_over_2_5"])
                    probs_btts[name].append(market["both_teams_to_score_yes"])

                if rho_fit is not None:
                    # Keep the expected-goals input model fixed across comparisons:
                    # Dixon-Coles changes score dependence, not the rate estimator.
                    rates = unweighted.predict(
                        home_team=fixture.home_team,
                        away_team=fixture.away_team,
                        competition=fixture.competition,
                    )
                    dc_result = dixon_coles_score_model(
                        rates["home_expected_goals"], rates["away_expected_goals"],
                        rho=rho_fit["rho"],
                    )
                    dc_score_markets = scoreline_market_probabilities(dc_result["score_matrix"])
                    dc = dc_score_markets["probabilities"]
                    scoreline_predictions["dixon_coles"].append(dc_score_markets)
                    probs_1x2["dixon_coles"].append([
                        dc["home_win"], dc["draw"], dc["away_win"]
                    ])
                    probs_o25["dixon_coles"].append(dc["total_over_2_5"])
                    probs_btts["dixon_coles"].append(dc["both_teams_to_score_yes"])

            model_reports = {}
            scoreline_binary_markets = {
                "over_0_5": ("total_over_0_5", lambda row: int(row.home_goals + row.away_goals > 0)),
                "over_1_5": ("total_over_1_5", lambda row: int(row.home_goals + row.away_goals > 1)),
                "over_2_5": ("total_over_2_5", lambda row: int(row.home_goals + row.away_goals > 2)),
                "over_3_5": ("total_over_3_5", lambda row: int(row.home_goals + row.away_goals > 3)),
                "over_4_5": ("total_over_4_5", lambda row: int(row.home_goals + row.away_goals > 4)),
                "btts": ("both_teams_to_score_yes", lambda row: int(row.home_goals > 0 and row.away_goals > 0)),
                "home_team_over_0_5": ("home_team_over_0_5", lambda row: int(row.home_goals > 0)),
                "home_team_over_1_5": ("home_team_over_1_5", lambda row: int(row.home_goals > 1)),
                "home_team_over_2_5": ("home_team_over_2_5", lambda row: int(row.home_goals > 2)),
                "away_team_over_0_5": ("away_team_over_0_5", lambda row: int(row.away_goals > 0)),
                "away_team_over_1_5": ("away_team_over_1_5", lambda row: int(row.away_goals > 1)),
                "away_team_over_2_5": ("away_team_over_2_5", lambda row: int(row.away_goals > 2)),
            }
            scoreline_market_ids = {
                "over_0_5": "over_0_5",
                "over_1_5": "over_1_5",
                "over_2_5": "over_2_5",
                "over_3_5": "over_3_5",
                "over_4_5": "over_4_5",
                "btts": "both_teams_to_score",
                "home_team_over_0_5": "home_team_over_0_5",
                "home_team_over_1_5": "home_team_over_1_5",
                "home_team_over_2_5": "home_team_over_2_5",
                "away_team_over_0_5": "away_team_over_0_5",
                "away_team_over_1_5": "away_team_over_1_5",
                "away_team_over_2_5": "away_team_over_2_5",
                "correct_score": "correct_score",
            }
            scoreline_market_contracts = {}
            for report_key, market_id in scoreline_market_ids.items():
                definition = get_market(market_id)
                scoreline_market_contracts[report_key] = {
                    "market_id": definition.market_id,
                    "probability_kind": definition.probability_kind,
                    "outcomes": list(definition.outcomes),
                    "lifecycle_status": definition.status,
                    "settlement_basis": definition.settlement_basis,
                }

            for name in model_names:
                scoreline_report = {}
                for market_name, (probability_key, outcome_fn) in scoreline_binary_markets.items():
                    scoreline_report[market_name] = binary_classification_metrics(
                        [outcome_fn(row) for row in evaluation],
                        [item["probabilities"][probability_key] for item in scoreline_predictions[name]],
                    )
                correct_keys = list(scoreline_predictions[name][0]["correct_score"])
                correct_probabilities = [
                    [item["correct_score"][key] for key in correct_keys]
                    for item in scoreline_predictions[name]
                ]
                scoreline_report["correct_score"] = multiclass_metrics(
                    [correct_keys.index(label) for label in scoreline_labels],
                    correct_probabilities,
                )
                model_reports[name] = {
                    "one_x_two": multiclass_metrics(labels_1x2, probs_1x2[name]),
                    "over_2_5": binary_classification_metrics(labels_o25, probs_o25[name]),
                    "both_teams_to_score": binary_classification_metrics(labels_btts, probs_btts[name]),
                    "scoreline_markets": scoreline_report,
                }
            report.update({
                "status": "scored",
                "half_life_days": half_life_days,
                "unweighted_training_rows": unweighted.training_rows,
                "time_decayed_training_rows": weighted.training_rows,
                "time_decayed_effective_sample_size": round(weighted.effective_sample_size, 6),
                "models": model_reports,
                "scoreline_market_contracts": scoreline_market_contracts,
            })
            if rho_fit is not None:
                report["dixon_coles_rho"] = rho_fit
                report["dixon_coles_rate_baseline"] = "unweighted_expected_goals"
            elif historical_goal_forecasts:
                report["dixon_coles_status"] = "not_scored_insufficient_or_invalid_rho_history"
                report["dixon_coles_reason"] = rho_error
            else:
                report["dixon_coles_status"] = "not_scored_no_archived_pre_match_forecasts"

            report["comparisons_vs_unweighted"] = {
                name: {
                    market: {
                        metric: model_reports[name][market][metric]
                        - model_reports["unweighted"][market][metric]
                        for metric in ("log_loss", "brier_score")
                    }
                    for market in ("one_x_two", "over_2_5", "both_teams_to_score")
                }
                for name in model_names if name != "unweighted"
            }
        reports.append(report)

    return {
        "evaluation_method": "rolling_origin_refit_availability_aware",
        "markets": ["full_time_1x2", "goal_totals_0_5_to_4_5", "home_team_totals_0_5_to_2_5", "away_team_totals_0_5_to_2_5", "both_teams_to_score", "correct_score_0_0_to_4_4_plus_other"],
        "window_count": len(reports),
        "windows": reports,
        "interpretation": {
            "negative_metric_delta": "comparison model scored better than unweighted baseline",
            "positive_metric_delta": "unweighted baseline scored better than comparison model",
        },
        "limitations": [
            "Dixon-Coles requires genuine archived pre-match expected-goals forecasts; it is not inferred retrospectively.",
            "Dixon-Coles currently uses the unweighted expected-goals estimator to isolate the low-score correction effect.",
            "Only supplied historical records and forecast timestamps are audited; source authenticity requires separate verification.",
            "No profitability, market value, or predictive superiority claim follows from this evaluation framework.",
        ],
    }

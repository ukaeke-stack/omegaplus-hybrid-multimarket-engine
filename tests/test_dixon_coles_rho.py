from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.models.dixon_coles_rho import HistoricalGoalForecast, fit_dixon_coles_rho

UTC = timezone.utc
CUTOFF = datetime(2025, 8, 1, tzinfo=UTC)


def paired(mid, day, hg, ag, retrieved_hours=2, home_xg=1.4, away_xg=1.1):
    kickoff = CUTOFF - timedelta(days=day)
    result = MatchRecord(mid, kickoff, "League", "Home", "Away", hg, ag, "archive",
                         kickoff + timedelta(hours=retrieved_hours))
    forecast = HistoricalGoalForecast(
        mid, kickoff - timedelta(hours=1), kickoff - timedelta(days=1), home_xg, away_xg,
        source="archive-provider", source_record_id=f"forecast-{mid}",
        archive_retrieved_at_utc=kickoff - timedelta(minutes=30),
    )
    return forecast, result


def test_estimates_rho_from_pre_match_forecasts_and_available_results():
    pairs = [paired(str(i), i + 1, 0 if i % 3 == 0 else (1 if i % 3 == 1 else 2),
                    0 if i % 4 == 0 else (1 if i % 4 == 1 else 2)) for i in range(80)]
    fit = fit_dixon_coles_rho([p[0] for p in pairs], [p[1] for p in pairs],
                              fit_cutoff_utc=CUTOFF, minimum_matches=50)
    assert fit["training_matches"] == 80
    assert -1 < fit["rho"] < 1
    assert fit["forecast_provenance_required"] is True


def test_results_retrieved_after_cutoff_are_excluded():
    pairs = [paired(str(i), i + 1, i % 3, i % 2) for i in range(55)]
    late = paired("late", 1, 5, 0, retrieved_hours=24 * 60)
    pairs.append(late)
    fit = fit_dixon_coles_rho([p[0] for p in pairs], [p[1] for p in pairs],
                              fit_cutoff_utc=CUTOFF, minimum_matches=50)
    assert fit["training_matches"] == 55


def test_rejects_forecast_generated_after_kickoff_or_model_fit_after_generation():
    forecast, result = paired("x", 1, 1, 0)
    provenance = {"source": "archive-provider", "source_record_id": "forecast-x",
                  "archive_retrieved_at_utc": result.kickoff_utc - timedelta(minutes=30)}
    bad = HistoricalGoalForecast("x", result.kickoff_utc + timedelta(seconds=1),
                                 result.kickoff_utc, 1.4, 1.1, **provenance)
    with pytest.raises(ValueError, match="before kickoff"):
        fit_dixon_coles_rho([bad], [result], fit_cutoff_utc=CUTOFF, minimum_matches=1)
    bad2 = HistoricalGoalForecast("x", result.kickoff_utc - timedelta(hours=1),
                                  result.kickoff_utc, 1.4, 1.1, **provenance)
    with pytest.raises(ValueError, match="fit cutoff"):
        fit_dixon_coles_rho([bad2], [result], fit_cutoff_utc=CUTOFF, minimum_matches=1)


def test_requires_minimum_history_and_complete_pairing():
    forecast, result = paired("x", 1, 1, 0)
    with pytest.raises(ValueError, match="insufficient"):
        fit_dixon_coles_rho([forecast], [result], fit_cutoff_utc=CUTOFF, minimum_matches=2)
    with pytest.raises(ValueError, match="no paired result"):
        fit_dixon_coles_rho([forecast], [], fit_cutoff_utc=CUTOFF, minimum_matches=1)


def test_forecast_archive_retrieved_after_kickoff_is_rejected():
    forecast, result = paired("late-archive", 1, 1, 0)
    bad = HistoricalGoalForecast(
        forecast.match_id, forecast.forecast_generated_at_utc,
        forecast.model_fit_cutoff_utc, forecast.home_expected_goals,
        forecast.away_expected_goals, source=forecast.source,
        source_record_id=forecast.source_record_id,
        archive_retrieved_at_utc=result.kickoff_utc + timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="archive must be retrieved"):
        fit_dixon_coles_rho([bad], [result], fit_cutoff_utc=CUTOFF, minimum_matches=1)


def test_missing_archive_provenance_is_rejected_by_direct_rho_fitter():
    forecast, result = paired("missing-archive", 1, 1, 0)
    bad = HistoricalGoalForecast(
        forecast.match_id, forecast.forecast_generated_at_utc,
        forecast.model_fit_cutoff_utc, forecast.home_expected_goals,
        forecast.away_expected_goals, source=forecast.source,
        source_record_id=forecast.source_record_id,
    )
    with pytest.raises(ValueError, match="archive retrieval provenance"):
        fit_dixon_coles_rho([bad], [result], fit_cutoff_utc=CUTOFF, minimum_matches=1)



def test_forecast_archive_retrieved_before_generation_is_rejected():
    forecast, result = paired("early-archive", 1, 1, 0)
    bad = HistoricalGoalForecast(
        forecast.match_id, forecast.forecast_generated_at_utc,
        forecast.model_fit_cutoff_utc, forecast.home_expected_goals,
        forecast.away_expected_goals, source=forecast.source,
        source_record_id=forecast.source_record_id,
        archive_retrieved_at_utc=forecast.forecast_generated_at_utc - timedelta(seconds=1),
    )
    with pytest.raises(ValueError, match="archive must be retrieved"):
        fit_dixon_coles_rho([bad], [result], fit_cutoff_utc=CUTOFF, minimum_matches=1)

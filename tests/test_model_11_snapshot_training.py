from dataclasses import replace
from datetime import date

import pytest

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord
from omegaplus_engine.models.model_11_snapshot_training import (
    fit_model_11_unordered_historical_snapshot,
)

SHA = "a" * 64
LICENCE = "CC BY 4.0"


def records():
    teams = ["A", "B", "C", "D"]
    result = []
    for index in range(40):
        home = teams[index % 4]
        away = teams[(index + 1) % 4]
        result.append(WorldFootballDatabaseRecord(
            match_id=f"wfd-{index:03d}",
            competition_id="league-1",
            competition_name="League One",
            country="Testland",
            season="2020/21",
            round=None,
            match_date=None if index % 3 == 0 else date(2020, 8, 1),
            kickoff_utc=None,
            date_precision="unknown" if index % 3 == 0 else "date",
            home_team=home,
            away_team=away,
            home_goals=2 if home in {"A", "B"} else 1,
            away_goals=1 if away in {"A", "B"} else 0,
            upstream_source="source-x",
            upstream_source_url="https://example.test/source",
            upstream_licence=LICENCE,
            source_row_number=index + 2,
        ))
    return result


def fit(rows=None, **overrides):
    arguments = {
        "source_release_sha256": SHA,
        "canonical_snapshot_sha256": "b" * 64,
        "competition_id": "league-1",
        "approved_training_licences": [LICENCE],
    }
    arguments.update(overrides)
    return fit_model_11_unordered_historical_snapshot(
        records() if rows is None else rows, **arguments
    )


def test_trains_with_date_only_and_unknown_date_rows_without_fabricating_time():
    model = fit()
    assert model.converged is True
    assert model.training_rows == 40
    assert model.chronology_used is False
    assert model.benchmark_eligible is False
    assert model.forecasting_authorized is False
    assert model.production_authorized is False
    assert model.source_release_sha256 == SHA


def test_estimated_rates_are_positive_and_explicitly_experimental():
    model = fit()
    rates = model.estimate_fixture_rates(home_team="A", away_team="D")
    assert rates["home_expected_goals"] > 0
    assert rates["away_expected_goals"] > 0
    assert rates["benchmark_eligible"] is False
    assert rates["forecasting_authorized"] is False
    assert "not a validated match forecast" in rates["warning"]


def test_unapproved_row_level_licences_are_excluded_and_counted():
    rows = records()
    rows[0] = replace(rows[0], upstream_licence="unknown")
    model = fit(rows)
    assert model.training_rows == 39
    assert model.excluded_unapproved_rows == 1


def test_empty_allowlist_is_rejected():
    with pytest.raises(PermissionError, match="allowlist"):
        fit(approved_training_licences=[])


def test_invalid_source_digest_is_rejected():
    with pytest.raises(ValueError, match="SHA-256"):
        fit(source_release_sha256="not-a-digest")


def test_duplicate_match_ids_are_rejected():
    rows = records()
    rows[1] = replace(rows[1], match_id=rows[0].match_id)
    with pytest.raises(ValueError, match="duplicate match_id"):
        fit(rows)


def test_insufficient_licensed_rows_are_rejected():
    with pytest.raises(ValueError, match="at least 20 licensed rows"):
        fit(records()[:10])


def test_other_competitions_do_not_enter_the_fit():
    rows = records()
    rows.append(WorldFootballDatabaseRecord(
        match_id="other-league",
        competition_id="league-2",
        competition_name="Other League",
        country="Testland",
        season="2020/21",
        round=None,
        match_date=date(2020, 8, 1),
        kickoff_utc=None,
        date_precision="date",
        home_team="E",
        away_team="F",
        home_goals=9,
        away_goals=9,
        upstream_source="source-x",
        upstream_source_url="https://example.test/source",
        upstream_licence=LICENCE,
        source_row_number=100,
    ))
    model = fit(rows)
    assert model.training_rows == 40


def test_invalid_canonical_snapshot_digest_is_rejected():
    with pytest.raises(ValueError, match="canonical_snapshot_sha256"):
        fit(canonical_snapshot_sha256="invalid")


def test_experimental_inference_returns_normalized_market_probabilities():
    model = fit()
    result = model.infer_fixture_markets(home_team="A", away_team="D")
    markets = result["markets"]
    assert sum(markets[key] for key in ("home_win", "draw", "away_win")) == pytest.approx(1.0, abs=1e-10)
    assert 0.0 <= markets["both_teams_to_score_yes"] <= 1.0
    assert 0.0 <= markets["over_2_5_goals"] <= 1.0
    assert result["benchmark_eligible"] is False
    assert result["forecasting_authorized"] is False
    assert result["production_authorized"] is False
    assert result["probability_method"] == "independent_poisson"
    assert len(result["top_scorelines"]) == 5
    assert "not a real-world match forecast" in result["warning"]


def test_experimental_inference_rejects_unseen_teams():
    model = fit()
    with pytest.raises(ValueError, match="unknown teams"):
        model.infer_fixture_markets(home_team="A", away_team="Unseen FC")


def test_experimental_inference_rejects_same_team():
    model = fit()
    with pytest.raises(ValueError, match="unknown teams|distinct"):
        model.infer_fixture_markets(home_team="A", away_team="A")

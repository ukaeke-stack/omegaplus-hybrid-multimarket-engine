from dataclasses import replace
from datetime import date

import pytest

from omegaplus_engine.data.adapters_wfd import WorldFootballDatabaseRecord
from omegaplus_engine.models.model_11_season_aware import fit_model_11_season_aware

SHA = "a" * 64
LICENCE = "CC BY 4.0"


def records():
    teams = ["A", "B", "C", "D"]
    result = []
    for index in range(40):
        home, away = teams[index % 4], teams[(index + 1) % 4]
        result.append(WorldFootballDatabaseRecord(
            match_id=f"wfd-{index:03d}", competition_id="league-1",
            competition_name="League One", country="Testland",
            season="2020/21", round=None, match_date=date(2020, 8, 1),
            kickoff_utc=None, date_precision="date", home_team=home,
            away_team=away, home_goals=2 if home in {"A", "B"} else 1,
            away_goals=1 if away in {"A", "B"} else 0,
            upstream_source="source-x", upstream_source_url="https://example.test/source",
            upstream_licence=LICENCE, source_row_number=index + 2,
        ))
    return result


@pytest.mark.parametrize("licences", ["CC0-1.0", b"CC0-1.0"])
def test_string_allowlist_is_rejected(licences):
    with pytest.raises(ValueError, match="iterable of exact licence strings"):
        fit_model_11_season_aware(
            records(), source_release_sha256=SHA, canonical_snapshot_sha256="b" * 64,
            competition_id="league-1", approved_training_licences=licences,
        )


def test_generator_allowlist_is_reused_for_pooled_and_seasonal_fits():
    model = fit_model_11_season_aware(
        records(), source_release_sha256=SHA, canonical_snapshot_sha256="b" * 64,
        competition_id="league-1",
        approved_training_licences=(value for value in [LICENCE]),
    )
    assert model.pooled_model.training_rows == 40
    assert model.effects_for_season("2020/21").fallback_to_competition_baseline is False


def test_season_aware_fit_shrinks_season_effects_to_pooled_baseline():
    rows = records()
    rows += [
        replace(row, match_id=f"second-{row.match_id}", season="2021/22",
                home_goals=min(5, row.home_goals + 1))
        for row in records()
    ]
    model = fit_model_11_season_aware(
        rows, source_release_sha256=SHA, canonical_snapshot_sha256="b" * 64,
        competition_id="league-1", approved_training_licences=[LICENCE],
        prior_strength_rows=40,
    )
    season = model.effects_for_season("2020/21")
    assert season.fallback_to_competition_baseline is False
    assert season.training_rows == 40
    assert 0 < season.shrinkage_weight < 1
    assert set(season.attack) == set(model.pooled_model.attack)
    assert model.chronology_used is False
    assert model.benchmark_eligible is False
    assert model.forecasting_authorized is False
    assert model.production_authorized is False


def test_sparse_season_uses_explicit_pooled_fallback():
    rows = records()
    rows += [
        replace(row, match_id=f"sparse-{row.match_id}", season="sparse-season")
        for row in records()[:10]
    ]
    model = fit_model_11_season_aware(
        rows, source_release_sha256=SHA, canonical_snapshot_sha256="b" * 64,
        competition_id="league-1", approved_training_licences=[LICENCE],
    )
    season = model.effects_for_season("sparse-season")
    assert season.fallback_to_competition_baseline is True
    assert season.training_rows == 10
    assert season.shrinkage_weight == 0
    assert season.attack == model.pooled_model.attack


def test_unseen_season_returns_explicit_pooled_fallback():
    model = fit_model_11_season_aware(
        records(), source_release_sha256=SHA, canonical_snapshot_sha256="b" * 64,
        competition_id="league-1", approved_training_licences=[LICENCE],
    )
    season = model.effects_for_season("not-in-snapshot")
    assert season.fallback_to_competition_baseline is True
    assert season.training_rows == 0
    assert season.attack == model.pooled_model.attack


@pytest.mark.parametrize("value", [0, -1, float("inf"), True])
def test_invalid_prior_strength_is_rejected(value):
    with pytest.raises(ValueError, match="prior_strength_rows"):
        fit_model_11_season_aware(
            records(), source_release_sha256=SHA, canonical_snapshot_sha256="b" * 64,
            competition_id="league-1", approved_training_licences=[LICENCE],
            prior_strength_rows=value,
        )


def test_season_conditioned_rates_report_shrinkage_and_keep_authorization_false():
    model = fit_model_11_season_aware(
        records(), source_release_sha256=SHA, canonical_snapshot_sha256="b" * 64,
        competition_id="league-1", approved_training_licences=[LICENCE],
    )
    rates = model.estimate_fixture_rates(
        season="2020/21", home_team="A", away_team="D"
    )
    assert rates["home_expected_goals"] > 0
    assert rates["away_expected_goals"] > 0
    assert rates["fallback_to_competition_baseline"] is False
    assert rates["season_training_rows"] == 40
    assert rates["benchmark_eligible"] is False
    assert rates["forecasting_authorized"] is False
    assert rates["production_authorized"] is False


def test_season_conditioned_rates_identify_unseen_season_fallback():
    model = fit_model_11_season_aware(
        records(), source_release_sha256=SHA, canonical_snapshot_sha256="b" * 64,
        competition_id="league-1", approved_training_licences=[LICENCE],
    )
    rates = model.estimate_fixture_rates(
        season="future-season", home_team="A", away_team="D"
    )
    assert rates["fallback_to_competition_baseline"] is True
    assert rates["season_training_rows"] == 0
    assert rates["shrinkage_weight"] == 0

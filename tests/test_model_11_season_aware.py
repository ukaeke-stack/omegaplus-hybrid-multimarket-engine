from dataclasses import replace

import pytest

from omegaplus_engine.models.model_11_season_aware import (
    fit_model_11_season_aware,
)
from tests.test_model_11_snapshot_training import LICENCE, SHA, records


def test_season_aware_fit_shrinks_season_effects_to_pooled_baseline():
    rows = records()
    rows += [
        replace(row, match_id=f"second-{row.match_id}", season="2021/22",
                home_goals=min(5, row.home_goals + 1))
        for row in records()
    ]
    model = fit_model_11_season_aware(
        rows,
        source_release_sha256=SHA,
        canonical_snapshot_sha256="b" * 64,
        competition_id="league-1",
        approved_training_licences=[LICENCE],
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
        rows,
        source_release_sha256=SHA,
        canonical_snapshot_sha256="b" * 64,
        competition_id="league-1",
        approved_training_licences=[LICENCE],
    )
    season = model.effects_for_season("sparse-season")
    assert season.fallback_to_competition_baseline is True
    assert season.training_rows == 10
    assert season.shrinkage_weight == 0
    assert season.attack == model.pooled_model.attack


def test_unseen_season_returns_explicit_pooled_fallback():
    model = fit_model_11_season_aware(
        records(),
        source_release_sha256=SHA,
        canonical_snapshot_sha256="b" * 64,
        competition_id="league-1",
        approved_training_licences=[LICENCE],
    )
    season = model.effects_for_season("not-in-snapshot")
    assert season.fallback_to_competition_baseline is True
    assert season.training_rows == 0
    assert season.attack == model.pooled_model.attack


@pytest.mark.parametrize("value", [0, -1, float("inf"), True])
def test_invalid_prior_strength_is_rejected(value):
    with pytest.raises(ValueError, match="prior_strength_rows"):
        fit_model_11_season_aware(
            records(),
            source_release_sha256=SHA,
            canonical_snapshot_sha256="b" * 64,
            competition_id="league-1",
            approved_training_licences=[LICENCE],
            prior_strength_rows=value,
        )

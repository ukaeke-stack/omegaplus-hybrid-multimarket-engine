from datetime import datetime, timezone

import pytest

from omegaplus_engine.research.strategy_lab import (
    ExperimentManifest,
    StrategySpec,
    TemporalFold,
)


UTC = timezone.utc


def dt(day: int, hour: int = 0) -> datetime:
    return datetime(2026, 1, day, hour, tzinfo=UTC)


def strategy() -> StrategySpec:
    return StrategySpec.from_parameters(
        strategy_id="goals-decay-v1",
        market_id="over_2_5",
        family="time_decayed_poisson",
        parameters={"half_life_days": 45, "weight": 0.7},
        hypothesis="Recent matches improve goal-rate estimates.",
        code_version="git:abc123",
        grammar_version="strategy-grammar-v1",
    )


def fold(
    fold_id: str = "fold-1",
    train_end: datetime | None = None,
    validation_start: datetime | None = None,
    validation_end: datetime | None = None,
) -> TemporalFold:
    return TemporalFold(
        fold_id=fold_id,
        train_start_utc=dt(1),
        train_end_utc=train_end or dt(5),
        validation_start_utc=validation_start or dt(5),
        validation_end_utc=validation_end or dt(8),
    )


def manifest(created_at: datetime | None = None) -> ExperimentManifest:
    return ExperimentManifest.create(
        strategy=strategy(),
        created_at_utc=created_at or dt(10),
        dataset_fingerprint="sha256:dataset-v4",
        feature_version="features-v2",
        information_cutoff_utc=dt(5),
        folds=(fold(),),
        holdout_id="sealed-2025",
        baseline_ids=("league-average-v1", "current-champion-v2"),
        metric_names=("log_loss", "brier_score"),
        promotion_policy_version="over-2.5-policy-v1",
    )


def test_strategy_parameters_are_canonical_and_returned_as_copies():
    first = StrategySpec.from_parameters(
        strategy_id="s1", market_id="over_2_5", family="poisson",
        parameters={"z": 1, "a": 2}, hypothesis="h", code_version="c",
        grammar_version="g",
    )
    second = StrategySpec.from_parameters(
        strategy_id="s1", market_id="over_2_5", family="poisson",
        parameters={"a": 2, "z": 1}, hypothesis="h", code_version="c",
        grammar_version="g",
    )
    assert first.parameters_json == second.parameters_json
    returned = first.parameters
    returned["a"] = 99
    assert first.parameters["a"] == 2


def test_strategy_rejects_non_finite_parameters():
    with pytest.raises(ValueError, match="finite JSON"):
        StrategySpec.from_parameters(
            strategy_id="s1", market_id="over_2_5", family="poisson",
            parameters={"weight": float("nan")}, hypothesis="h",
            code_version="c", grammar_version="g",
        )


def test_temporal_fold_rejects_training_after_validation_start():
    with pytest.raises(ValueError, match="training data must end"):
        fold(train_end=dt(6), validation_start=dt(5))


def test_manifest_id_is_stable_across_creation_timestamps():
    assert manifest(dt(10)).experiment_id == manifest(dt(11)).experiment_id


def test_manifest_changes_id_when_frozen_experiment_definition_changes():
    original = manifest()
    changed = ExperimentManifest.create(
        strategy=strategy(),
        created_at_utc=dt(10),
        dataset_fingerprint="sha256:different-dataset",
        feature_version="features-v2",
        information_cutoff_utc=dt(5),
        folds=(fold(),),
        holdout_id="sealed-2025",
        baseline_ids=("league-average-v1", "current-champion-v2"),
        metric_names=("log_loss", "brier_score"),
        promotion_policy_version="over-2.5-policy-v1",
    )
    assert original.experiment_id != changed.experiment_id


def test_manifest_rejects_overlapping_validation_folds():
    overlapping = (
        fold("fold-1", validation_start=dt(5), validation_end=dt(9)),
        TemporalFold(
            fold_id="fold-2",
            train_start_utc=dt(1),
            train_end_utc=dt(7),
            validation_start_utc=dt(8),
            validation_end_utc=dt(12),
        ),
    )
    with pytest.raises(ValueError, match="must not overlap"):
        ExperimentManifest.create(
            strategy=strategy(),
            created_at_utc=dt(13),
            dataset_fingerprint="sha256:dataset-v4",
            feature_version="features-v2",
            information_cutoff_utc=dt(5),
            folds=overlapping,
            holdout_id="sealed-2025",
            baseline_ids=("league-average-v1",),
            metric_names=("log_loss",),
            promotion_policy_version="policy-v1",
        )


def test_manifest_requires_unique_baselines_and_metrics():
    with pytest.raises(ValueError, match="baseline IDs must be unique"):
        ExperimentManifest.create(
            strategy=strategy(),
            created_at_utc=dt(10),
            dataset_fingerprint="sha256:dataset-v4",
            feature_version="features-v2",
            information_cutoff_utc=dt(5),
            folds=(fold(),),
            holdout_id="sealed-2025",
            baseline_ids=("same", "same"),
            metric_names=("log_loss",),
            promotion_policy_version="policy-v1",
        )

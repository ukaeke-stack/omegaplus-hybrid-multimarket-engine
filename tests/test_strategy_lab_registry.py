from datetime import datetime, timezone
import sqlite3

import pytest

from omegaplus_engine.strategy_lab.contracts import (
    ExperimentManifest, ExperimentState, FoldResult, PromotionDecision, StrategyCandidate,
)
from omegaplus_engine.strategy_lab.registry import ExperimentRegistry, RegistryConflictError

NOW = datetime(2026, 12, 14, 8, 0, tzinfo=timezone.utc)


def make_candidate():
    return StrategyCandidate.create(
        market_id="match_goals_over_2_5", grammar_version="v1", code_version="abc123",
        hypothesis="Test a fixed recency window", parameters={"decay_days": 90},
    )


def make_manifest(**changes):
    values = dict(
        candidate=make_candidate(), created_at=NOW, data_fingerprint="sha256:dataset-v1",
        source_provenance="verified-import-v1", feature_version="features-v2",
        information_cutoff=datetime(2026, 12, 13, 23, 0, tzinfo=timezone.utc),
        fold_plan=[{"fold": 1, "train_end": "2026-10-01", "test_start": "2026-10-02"}],
        holdout_id="sealed-holdout-v1", baseline_ids=("league_prevalence_v1",),
        champion_id=None, policy_version="promotion-v1",
    )
    values.update(changes)
    return ExperimentManifest.create(**values)


def make_result(**changes):
    values = dict(
        experiment_id=make_manifest().experiment_id, fold_id="fold-1",
        market_id="match_goals_over_2_5", sample_size=120, log_loss=0.55,
        brier_score=0.19, baseline_log_loss=0.61, baseline_brier_score=0.22,
        evaluated_at=NOW,
    )
    values.update(changes)
    return FoldResult(**values)


def test_manifest_registration_is_idempotent_and_conflicts_fail_closed(tmp_path):
    registry = ExperimentRegistry(tmp_path / "experiments.db")
    manifest = make_manifest()
    assert registry.register_experiment(manifest) is True
    assert registry.register_experiment(manifest) is False
    altered = make_manifest(feature_version="features-v3")
    object.__setattr__(altered, "experiment_id", manifest.experiment_id)
    with pytest.raises(RegistryConflictError):
        registry.register_experiment(altered)
    registry.close()


def test_fold_results_require_parent_and_matching_market_and_are_idempotent(tmp_path):
    registry = ExperimentRegistry(tmp_path / "experiments.db")
    manifest = make_manifest()
    registry.register_experiment(manifest)
    result = make_result(experiment_id=manifest.experiment_id)
    assert registry.append_fold_result(result) is True
    assert registry.append_fold_result(result) is False
    with pytest.raises(RegistryConflictError):
        registry.append_fold_result(make_result(
            experiment_id=manifest.experiment_id, log_loss=0.51
        ))
    with pytest.raises(ValueError, match="market_id"):
        registry.append_fold_result(make_result(
            experiment_id=manifest.experiment_id, market_id="another_market"
        ))
    with pytest.raises(KeyError):
        registry.append_fold_result(make_result(experiment_id="missing"))
    registry.close()


def test_decisions_are_appended_not_replaced(tmp_path):
    registry = ExperimentRegistry(tmp_path / "experiments.db")
    manifest = make_manifest()
    registry.register_experiment(manifest)
    first = PromotionDecision(
        manifest.experiment_id, ExperimentState.EVALUATED, "promotion-v1", NOW,
        "Historical evaluation complete",
    )
    second = PromotionDecision(
        manifest.experiment_id, ExperimentState.REJECTED, "promotion-v1", NOW,
        "Prospective evidence insufficient",
    )
    assert registry.append_decision(first) is True
    assert registry.append_decision(first) is False
    assert registry.append_decision(second) is True
    assert len(registry.list_decisions(manifest.experiment_id)) == 2
    registry.close()


def test_append_only_triggers_reject_updates_and_deletes(tmp_path):
    registry = ExperimentRegistry(tmp_path / "experiments.db")
    manifest = make_manifest()
    registry.register_experiment(manifest)
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute(
            "UPDATE experiments SET market_id='tampered' WHERE experiment_id=?",
            (manifest.experiment_id,),
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute(
            "DELETE FROM experiments WHERE experiment_id=?", (manifest.experiment_id,)
        )
    registry.close()


def test_registry_reopens_persistent_database_and_lists_by_market(tmp_path):
    path = tmp_path / "persistent.db"
    manifest = make_manifest()
    with ExperimentRegistry(path) as registry:
        registry.register_experiment(manifest)
    with ExperimentRegistry(path) as reopened:
        assert reopened.get_experiment(manifest.experiment_id)["market_id"] == "match_goals_over_2_5"
        assert len(reopened.list_experiments(market_id="match_goals_over_2_5")) == 1
        assert reopened.list_experiments(market_id="wrong-market") == []


def test_list_limits_are_validated(tmp_path):
    with ExperimentRegistry(tmp_path / "experiments.db") as registry:
        with pytest.raises(ValueError):
            registry.list_experiments(limit=0)
        with pytest.raises(ValueError):
            registry.list_experiments(offset=-1)

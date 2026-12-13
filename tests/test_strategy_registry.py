from datetime import datetime, timedelta, timezone
import sqlite3

import pytest

from omegaplus_engine.strategy.contracts import ExperimentManifest, FoldComparison, StrategyCandidate
from omegaplus_engine.strategy.registry import ExperimentRegistry

UTC = timezone.utc


def candidate(**overrides):
    values = {"market_id": "over_2_5", "strategy_family": "poisson_decay",
              "parameters": {"half_life_days": 120, "prior_strength": 8.0},
              "code_version": "git:abc123", "hypothesis": "Recent matches should carry more signal."}
    values.update(overrides)
    return StrategyCandidate(**values)


def manifest(*, model=None):
    fit = datetime(2024, 1, 1, tzinfo=UTC)
    return ExperimentManifest(
        candidate=model or candidate(), dataset_fingerprint="sha256:dataset-v1", feature_version="features-v1",
        fit_cutoff_utc=fit, evaluation_windows=((fit + timedelta(days=1), fit + timedelta(days=31)),),
        benchmark_ids=("league_base_rate", "champion_v1"), metric_names=("log_loss", "brier_score"),
        holdout_id="sealed-2024-q1", policy_version="promotion-v1",
    )


def test_candidate_identity_is_deterministic_and_parameter_order_independent():
    first = candidate(parameters={"a": 1, "b": 2})
    second = candidate(parameters={"b": 2, "a": 1})
    assert first.candidate_id == second.candidate_id
    assert first.parameters_json == second.parameters_json


def test_candidate_rejects_non_finite_parameters():
    with pytest.raises(ValueError, match="finite JSON"):
        candidate(parameters={"bad": float("nan")})


def test_manifest_requires_timezone_aware_fit_cutoff():
    fit = datetime(2024, 1, 1)
    with pytest.raises(ValueError, match="timezone-aware"):
        ExperimentManifest(candidate=candidate(), dataset_fingerprint="x", feature_version="v1",
            fit_cutoff_utc=fit,
            evaluation_windows=((datetime(2024, 1, 2, tzinfo=UTC), datetime(2024, 2, 1, tzinfo=UTC)),),
            benchmark_ids=("base",), metric_names=("log_loss",), holdout_id="sealed", policy_version="v1")


def test_manifest_rejects_fit_cutoff_after_evaluation_window_start():
    fit = datetime(2024, 1, 10, tzinfo=UTC)
    with pytest.raises(ValueError, match="earlier than every evaluation window"):
        ExperimentManifest(candidate=candidate(), dataset_fingerprint="x", feature_version="v1",
            fit_cutoff_utc=fit,
            evaluation_windows=((fit - timedelta(days=1), fit + timedelta(days=1)),),
            benchmark_ids=("base",), metric_names=("log_loss",), holdout_id="sealed", policy_version="v1")


def test_registry_register_is_idempotent_and_starts_proposed(tmp_path):
    registry = ExperimentRegistry(tmp_path / "experiments.sqlite")
    item = manifest()
    assert registry.register(item) == item.experiment_id
    assert registry.register(item) == item.experiment_id
    result = registry.get(item.experiment_id)
    assert result["status"] == "proposed"
    assert len(result["events"]) == 1
    assert registry.list_experiments(market_id="over_2_5")[0]["experiment_id"] == item.experiment_id
    registry.close()


def add_comparisons(registry, item):
    evaluated_at = datetime(2024, 2, 2, tzinfo=UTC)
    for benchmark_id in ("league_base_rate", "champion_v1"):
        registry.record_fold_comparison(
            item.experiment_id,
            FoldComparison(
                fold_index=0, benchmark_id=benchmark_id, sample_size=120,
                candidate_log_loss=0.61, candidate_brier_score=0.21,
                benchmark_log_loss=0.64, benchmark_brier_score=0.23,
                evaluated_at_utc=evaluated_at,
            ),
        )
    registry.record_evaluation_artifact(
        item.experiment_id,
        {"evidence_fingerprint": "sha256:test-evidence", "forecast_rows": []},
        recorded_at_utc=evaluated_at,
    )


def test_registry_requires_human_approval_and_valid_transitions():
    registry = ExperimentRegistry()
    item = manifest()
    registry.register(item, created_at_utc=datetime(2024, 1, 1, tzinfo=UTC))
    with pytest.raises(ValueError, match="human approval"):
        registry.record_event(item.experiment_id, "approved", actor="system", note="Looks good")
    with pytest.raises(ValueError, match="invalid experiment transition"):
        registry.record_event(item.experiment_id, "shadow", actor="researcher", note="Skip evaluation")
    with pytest.raises(ValueError, match="requires 2 fold comparisons"):
        registry.record_event(item.experiment_id, "evaluated", actor="runner", note="Evaluation complete")
    add_comparisons(registry, item)
    registry.record_event(item.experiment_id, "evaluated", actor="runner", note="Evaluation complete")
    registry.record_event(item.experiment_id, "shadow", actor="runner", note="Shadow run started")
    registry.record_event(item.experiment_id, "approved", actor="owner", note="Reviewed evidence", human_approval=True)
    assert registry.get(item.experiment_id)["status"] == "approved"
    registry.close()


def test_registry_manifest_and_events_are_append_only():
    registry = ExperimentRegistry()
    item = manifest()
    registry.register(item)
    with pytest.raises(sqlite3.IntegrityError, match="immutable"):
        registry._connection.execute("UPDATE experiments SET market_id = 'match_result_1x2'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute("DELETE FROM experiment_events")
    registry.close()


def test_registry_unknown_experiment_is_rejected():
    registry = ExperimentRegistry()
    with pytest.raises(KeyError, match="unknown experiment_id"):
        registry.get("missing")
    registry.close()


def test_registry_event_retry_is_idempotent():
    registry = ExperimentRegistry()
    item = manifest()
    registry.register(item, created_at_utc=datetime(2024, 1, 1, tzinfo=UTC))
    add_comparisons(registry, item)
    event_time = datetime(2024, 2, 3, tzinfo=UTC)
    first = registry.record_event(
        item.experiment_id, "evaluated", actor="runner", note="Evaluation complete",
        occurred_at_utc=event_time,
    )
    retry = registry.record_event(
        item.experiment_id, "evaluated", actor="runner", note="Evaluation complete",
        occurred_at_utc=event_time,
    )
    assert retry == first
    assert len(registry.get(item.experiment_id)["events"]) == 2
    registry.close()


def test_registry_rejects_out_of_order_lifecycle_timestamps():
    registry = ExperimentRegistry()
    item = manifest()
    registry.register(item, created_at_utc=datetime(2024, 1, 1, tzinfo=UTC))
    add_comparisons(registry, item)
    registry.record_event(
        item.experiment_id, "evaluated", actor="runner", note="Evaluation complete",
        occurred_at_utc=datetime(2024, 2, 3, tzinfo=UTC),
    )
    with pytest.raises(ValueError, match="non-decreasing"):
        registry.record_event(
            item.experiment_id, "shadow", actor="runner", note="Shadow started",
            occurred_at_utc=datetime(2024, 1, 31, tzinfo=UTC),
        )
    assert registry.get(item.experiment_id)["status"] == "evaluated"
    registry.close()



def test_fold_comparison_is_idempotent_and_required_before_evaluated():
    registry = ExperimentRegistry()
    item = manifest()
    registry.register(item, created_at_utc=datetime(2024, 1, 1, tzinfo=UTC))
    comparison = FoldComparison(
        fold_index=0, benchmark_id="league_base_rate", sample_size=100,
        candidate_log_loss=0.6, candidate_brier_score=0.2,
        benchmark_log_loss=0.7, benchmark_brier_score=0.25,
        evaluated_at_utc=datetime(2024, 2, 2, tzinfo=UTC),
    )
    first = registry.record_fold_comparison(item.experiment_id, comparison)
    assert registry.record_fold_comparison(item.experiment_id, comparison) == first
    with pytest.raises(ValueError, match="conflicting fold comparison"):
        registry.record_fold_comparison(
            item.experiment_id,
            FoldComparison(
                fold_index=0, benchmark_id="league_base_rate", sample_size=101,
                candidate_log_loss=0.6, candidate_brier_score=0.2,
                benchmark_log_loss=0.7, benchmark_brier_score=0.25,
                evaluated_at_utc=datetime(2024, 2, 2, tzinfo=UTC),
            ),
        )
    second = FoldComparison(
        fold_index=0, benchmark_id="champion_v1", sample_size=100,
        candidate_log_loss=0.6, candidate_brier_score=0.2,
        benchmark_log_loss=0.7, benchmark_brier_score=0.25,
        evaluated_at_utc=datetime(2024, 2, 2, tzinfo=UTC),
    )
    registry.record_fold_comparison(item.experiment_id, second)
    registry.record_evaluation_artifact(
        item.experiment_id,
        {"evidence_fingerprint": "sha256:fold-evidence", "forecast_rows": []},
        recorded_at_utc=datetime(2024, 2, 2, tzinfo=UTC),
    )
    registry.record_event(item.experiment_id, "evaluated", actor="runner", note="Complete",
                          occurred_at_utc=datetime(2024, 2, 3, tzinfo=UTC))
    assert registry.record_fold_comparison(item.experiment_id, comparison) == first
    assert len(registry.get(item.experiment_id)["fold_comparisons"]) == 2
    registry.close()


def test_fold_comparison_rejects_invalid_brier_score():
    with pytest.raises(ValueError, match="between 0 and 1"):
        FoldComparison(
            fold_index=0, benchmark_id="league_base_rate", sample_size=100,
            candidate_log_loss=0.6, candidate_brier_score=1.01,
            benchmark_log_loss=0.7, benchmark_brier_score=0.25,
            evaluated_at_utc=datetime(2024, 2, 2, tzinfo=UTC),
        )


def test_fold_comparison_rejects_unregistered_benchmark_and_early_evaluation():
    registry = ExperimentRegistry()
    item = manifest()
    registry.register(item, created_at_utc=datetime(2024, 1, 1, tzinfo=UTC))
    valid = dict(
        fold_index=0, sample_size=100, candidate_log_loss=0.6,
        candidate_brier_score=0.2, benchmark_log_loss=0.7,
        benchmark_brier_score=0.25,
    )
    with pytest.raises(ValueError, match="pre-registered benchmark"):
        registry.record_fold_comparison(
            item.experiment_id,
            FoldComparison(benchmark_id="unregistered", evaluated_at_utc=datetime(2024, 2, 2, tzinfo=UTC), **valid),
        )
    with pytest.raises(ValueError, match="before its evaluation window ends"):
        registry.record_fold_comparison(
            item.experiment_id,
            FoldComparison(benchmark_id="league_base_rate", evaluated_at_utc=datetime(2024, 1, 31, tzinfo=UTC), **valid),
        )
    registry.close()


def test_evaluation_artifact_is_immutable_and_idempotent():
    registry = ExperimentRegistry()
    item = manifest()
    registry.register(item, created_at_utc=datetime(2024, 1, 1, tzinfo=UTC))
    evidence = {"evidence_fingerprint": "sha256:abc", "forecast_rows": [{"match_id": "m1"}]}
    recorded = datetime(2024, 2, 2, tzinfo=UTC)
    first = registry.record_evaluation_artifact(item.experiment_id, evidence, recorded_at_utc=recorded)
    assert registry.record_evaluation_artifact(item.experiment_id, evidence, recorded_at_utc=recorded) == first
    with pytest.raises(ValueError, match="conflicting evaluation artifact"):
        registry.record_evaluation_artifact(
            item.experiment_id,
            {"evidence_fingerprint": "sha256:changed", "forecast_rows": []},
            recorded_at_utc=recorded,
        )
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute("UPDATE experiment_evaluation_artifacts SET evidence_json = '{}'")
    with pytest.raises(sqlite3.IntegrityError, match="append-only"):
        registry._connection.execute("DELETE FROM experiment_evaluation_artifacts")
    assert registry.get(item.experiment_id)["evaluation_artifact"]["artifact_id"] == first
    registry.close()


def test_manifest_rejects_fold_fit_cutoff_count_mismatch():
    fit = datetime(2024, 1, 1, tzinfo=UTC)
    with pytest.raises(ValueError, match="one cutoff per evaluation window"):
        ExperimentManifest(
            candidate=candidate(), dataset_fingerprint="sha256:" + "d" * 64,
            feature_version="features-v1", fit_cutoff_utc=fit,
            evaluation_windows=(
                (fit + timedelta(days=1), fit + timedelta(days=2)),
                (fit + timedelta(days=3), fit + timedelta(days=4)),
            ),
            benchmark_ids=("league_base_rate",), metric_names=("brier_score", "log_loss"),
            holdout_id="sealed", policy_version="v1",
            fold_fit_cutoffs_utc=(fit,),
        )

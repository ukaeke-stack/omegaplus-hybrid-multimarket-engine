from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.evaluation.over25_candidate_comparison import (
    compare_over25_candidates_on_common_holdout,
)

UTC = timezone.utc
FP = "a" * 64


def rows(count=100):
    start = datetime(2025, 1, 1, tzinfo=UTC)
    result = []
    for index in range(count):
        label = index % 2
        result.append({
            "match_id": f"fixture-{index}",
            "kickoff_utc": start + timedelta(days=index),
            "label": label,
            "feature_evidence_fingerprint": FP,
            "probabilities": {
                "candidate-a": 0.8 if label else 0.2,
                "candidate-b": 0.6 if label else 0.4,
            },
        })
    return result


def compare(data=None):
    return compare_over25_candidates_on_common_holdout(
        rows() if data is None else data,
        candidate_ids=["candidate-a", "candidate-b"],
        fit_cutoffs_utc={
            "candidate-a": datetime(2024, 12, 1, tzinfo=UTC),
            "candidate-b": datetime(2024, 12, 15, tzinfo=UTC),
        },
        evaluation_cutoff_utc=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_compares_candidates_on_same_fixture_set_and_returns_no_authority():
    result = compare()
    assert result["descriptive_order_by_log_loss_then_brier"] == ["candidate-a", "candidate-b"]
    assert result["candidate_results"][0]["metrics"]["sample_size"] == 100
    assert result["promotion_eligible"] is False
    assert result["champion_selected"] is False
    assert result["forecasting_authorized"] is False
    assert result["production_authorized"] is False


def test_rejects_duplicate_candidate_ids():
    with pytest.raises(ValueError, match="unique"):
        compare_over25_candidates_on_common_holdout(
            rows(), candidate_ids=["candidate-a", "candidate-a"],
            fit_cutoffs_utc={"candidate-a": datetime(2024, 1, 1, tzinfo=UTC)},
            evaluation_cutoff_utc=datetime(2026, 1, 1, tzinfo=UTC),
        )


def test_rejects_missing_candidate_probability():
    data = rows()
    del data[0]["probabilities"]["candidate-b"]
    with pytest.raises(ValueError, match="exactly every candidate"):
        compare(data)


def test_rejects_fixture_before_latest_candidate_fit_cutoff():
    data = rows()
    data[0]["kickoff_utc"] = datetime(2024, 12, 10, tzinfo=UTC)
    with pytest.raises(ValueError, match="training period"):
        compare(data)


def test_rejects_invalid_evidence_fingerprint():
    data = rows()
    data[0]["feature_evidence_fingerprint"] = "not-a-fingerprint"
    with pytest.raises(ValueError, match="SHA-256"):
        compare(data)


def test_rejects_unordered_or_duplicate_fixture_rows():
    data = rows()
    data[1]["match_id"] = data[0]["match_id"]
    with pytest.raises(ValueError, match="unique"):
        compare(data)


def test_rejects_single_class_holdout():
    data = rows()
    for row in data:
        row["label"] = 1
    with pytest.raises(ValueError, match="both Over and Under"):
        compare(data)


def test_rejects_non_finite_probability():
    data = rows()
    data[0]["probabilities"]["candidate-a"] = float("nan")
    with pytest.raises(ValueError, match="finite"):
        compare(data)


def test_paired_bootstrap_reports_deterministic_uncertainty_without_authority():
    first = compare_over25_candidates_on_common_holdout(
        rows(), candidate_ids=["candidate-a", "candidate-b"],
        fit_cutoffs_utc={
            "candidate-a": datetime(2024, 12, 1, tzinfo=UTC),
            "candidate-b": datetime(2024, 12, 15, tzinfo=UTC),
        },
        evaluation_cutoff_utc=datetime(2026, 1, 1, tzinfo=UTC),
        bootstrap_resamples=300,
        bootstrap_seed=44,
    )
    second = compare_over25_candidates_on_common_holdout(
        rows(), candidate_ids=["candidate-a", "candidate-b"],
        fit_cutoffs_utc={
            "candidate-a": datetime(2024, 12, 1, tzinfo=UTC),
            "candidate-b": datetime(2024, 12, 15, tzinfo=UTC),
        },
        evaluation_cutoff_utc=datetime(2026, 1, 1, tzinfo=UTC),
        bootstrap_resamples=300,
        bootstrap_seed=44,
    )
    interval = first["paired_bootstrap_uncertainty_vs_first_candidate"][0]
    assert interval["mean_log_loss_delta"] > 0
    assert interval["log_loss_delta_interval"] == second["paired_bootstrap_uncertainty_vs_first_candidate"][0]["log_loss_delta_interval"]
    assert first["champion_selected"] is False
    assert first["production_authorized"] is False


def test_paired_bootstrap_rejects_too_few_resamples():
    with pytest.raises(ValueError, match="200 to 10000"):
        compare_over25_candidates_on_common_holdout(
            rows(), candidate_ids=["candidate-a", "candidate-b"],
            fit_cutoffs_utc={
                "candidate-a": datetime(2024, 12, 1, tzinfo=UTC),
                "candidate-b": datetime(2024, 12, 15, tzinfo=UTC),
            },
            evaluation_cutoff_utc=datetime(2026, 1, 1, tzinfo=UTC),
            bootstrap_resamples=50,
        )


def test_paired_bootstrap_uses_chronological_moving_blocks_and_validates_length():
    kwargs = {
        "candidate_ids": ["candidate-a", "candidate-b"],
        "fit_cutoffs_utc": {
            "candidate-a": datetime(2024, 12, 1, tzinfo=UTC),
            "candidate-b": datetime(2024, 12, 15, tzinfo=UTC),
        },
        "evaluation_cutoff_utc": datetime(2026, 1, 1, tzinfo=UTC),
        "bootstrap_resamples": 300,
        "bootstrap_seed": 8,
    }
    result = compare_over25_candidates_on_common_holdout(rows(), **kwargs)
    assert result["bootstrap"]["method"] == "paired_moving_block"
    assert result["bootstrap"]["block_length"] >= 2
    with pytest.raises(ValueError, match="bootstrap_block_length"):
        compare_over25_candidates_on_common_holdout(
            rows(), **kwargs, bootstrap_block_length=1
        )

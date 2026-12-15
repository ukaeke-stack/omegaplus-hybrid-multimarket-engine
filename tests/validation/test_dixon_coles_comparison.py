import pytest

from omegaplus_engine.validation.dixon_coles_comparison import (
    compare_dixon_coles_validation,
)


def artifact(count=120, candidate_brier=0.16, baseline_brier=0.20):
    rows = []
    for i in range(count):
        rows.append({
            "match_id": f"m{i}",
            "candidate_brier": candidate_brier + (i % 3) * 0.001,
            "baseline_brier": baseline_brier + (i % 3) * 0.001,
            "candidate_log_loss": 0.55 + (i % 4) * 0.001,
            "baseline_log_loss": 0.62 + (i % 4) * 0.001,
        })
    return {
        "status": "validation_evaluation_only",
        "market_id": "over_2_5",
        "promotion_eligible": False,
        "test_partition_accessed": False,
        "evidence_fingerprint": "sha256:test",
        "scored_rows": rows,
    }


def test_reports_paired_bootstrap_and_permutation_diagnostics():
    result = compare_dixon_coles_validation(
        artifact(), bootstrap_resamples=500, permutation_resamples=500,
        random_seed=7,
    )
    assert result["sample_size"] == 120
    assert result["market_id"] == "over_2_5"
    assert result["promotion_eligible"] is False
    assert result["test_partition_accessed"] is False
    brier = result["metrics"]["brier"]
    assert brier["mean_loss_reduction"] > 0
    assert brier["bootstrap_confidence_interval"]["lower"] > 0
    assert 0 < brier["paired_sign_flip_permutation"]["two_sided_p_value"] <= 1
    assert brier["candidate_better_match_fraction"] == 1.0


def test_is_reproducible_for_fixed_seed():
    kwargs = {"bootstrap_resamples": 300, "permutation_resamples": 300, "random_seed": 19}
    first = compare_dixon_coles_validation(artifact(), **kwargs)
    second = compare_dixon_coles_validation(artifact(), **kwargs)
    assert first == second


def test_rejects_invalid_market_or_authorization_flags():
    data = artifact()
    data["market_id"] = "btts_yes"
    with pytest.raises(ValueError, match="Over 2.5"):
        compare_dixon_coles_validation(data)
    data = artifact()
    data["promotion_eligible"] = True
    with pytest.raises(ValueError, match="boundary flags"):
        compare_dixon_coles_validation(data)


def test_rejects_invalid_score_rows_and_sample_size():
    data = artifact()
    data["scored_rows"][0]["candidate_brier"] = float("nan")
    with pytest.raises(ValueError, match="finite and non-negative"):
        compare_dixon_coles_validation(data)
    data = artifact(10)
    with pytest.raises(ValueError, match="below minimum_sample_size"):
        compare_dixon_coles_validation(data)


def test_rejects_duplicate_ids_and_bad_resampling_parameters():
    data = artifact()
    data["scored_rows"][1]["match_id"] = data["scored_rows"][0]["match_id"]
    with pytest.raises(ValueError, match="unique"):
        compare_dixon_coles_validation(data)
    with pytest.raises(ValueError, match="bootstrap_resamples"):
        compare_dixon_coles_validation(artifact(), bootstrap_resamples=10)

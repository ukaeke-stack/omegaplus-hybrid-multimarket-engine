import pytest

from omegaplus_engine.learning.paired_brier_evaluation import evaluate_paired_brier


def rows():
    result = []
    for index in range(120):
        target = index % 2
        baseline = 0.65 if target else 0.35
        candidate = 0.85 if target else 0.15
        result.append({
            "fixture_id": f"fixture-{index:03d}",
            "target_over_2_5": target,
            "baseline_probability": baseline,
            "candidate_probability": candidate,
        })
    return result


def test_paired_brier_evaluation_is_deterministic_and_detects_improvement():
    first = evaluate_paired_brier(rows(), bootstrap_replicates=1000, permutation_replicates=1000)
    second = evaluate_paired_brier(rows(), bootstrap_replicates=1000, permutation_replicates=1000)
    assert first == second
    assert first["sample_size"] == 120
    assert first["candidate_brier"] < first["baseline_brier"]
    assert first["candidate_brier_improvement"] > 0
    assert first["paired_bootstrap_95pct_ci"]["lower"] > 0
    assert first["paired_sign_flip_one_sided_p_value"] <= 0.05
    assert first["forecasting_authorized"] is False


def test_rejects_duplicate_fixture_ids():
    data = rows()
    data[1]["fixture_id"] = data[0]["fixture_id"]
    with pytest.raises(ValueError, match="duplicate fixture_id"):
        evaluate_paired_brier(data, bootstrap_replicates=1000, permutation_replicates=1000)


def test_rejects_invalid_probability_and_boolean_target():
    data = rows()
    data[0]["candidate_probability"] = 1.2
    with pytest.raises(ValueError, match="finite probability"):
        evaluate_paired_brier(data, bootstrap_replicates=1000, permutation_replicates=1000)
    data = rows()
    data[0]["target_over_2_5"] = True
    with pytest.raises(ValueError, match="integer 0 or 1"):
        evaluate_paired_brier(data, bootstrap_replicates=1000, permutation_replicates=1000)


def test_rejects_single_class_and_small_samples():
    data = rows()
    for row in data:
        row["target_over_2_5"] = 0
    with pytest.raises(ValueError, match="both target classes"):
        evaluate_paired_brier(data, bootstrap_replicates=1000, permutation_replicates=1000)
    with pytest.raises(ValueError, match="below minimum_sample_size"):
        evaluate_paired_brier(rows()[:20], minimum_sample_size=100,
                              bootstrap_replicates=1000, permutation_replicates=1000)


def test_rejects_non_finite_values_and_undersized_resampling():
    data = rows()
    data[0]["baseline_probability"] = float("nan")
    with pytest.raises(ValueError, match="finite probability"):
        evaluate_paired_brier(data, bootstrap_replicates=1000, permutation_replicates=1000)
    with pytest.raises(ValueError, match="at least 1000"):
        evaluate_paired_brier(rows(), bootstrap_replicates=100, permutation_replicates=1000)

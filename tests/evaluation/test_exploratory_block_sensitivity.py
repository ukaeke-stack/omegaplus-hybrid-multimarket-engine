import pytest

from omegaplus_engine.evaluation.exploratory_block_sensitivity import (
    exploratory_block_sign_flip_sensitivity,
)


def test_reports_explicit_block_lengths_and_keeps_final_partial_block():
    report = exploratory_block_sign_flip_sensitivity(
        [-0.2, 0.1, -0.3, 0.2, -0.1],
        block_lengths=[2, 3, 5],
    )

    assert report["status"] == "exploratory_sensitivity_only"
    assert report["not_preregistered_primary_test"] is True
    rows = report["block_sensitivity"]
    assert [row["block_length"] for row in rows] == [2, 3, 5]
    assert [row["block_count"] for row in rows] == [3, 2, 1]
    assert [row["final_partial_block_rows"] for row in rows] == [1, 2, 0]
    assert all(0 < row["raw_p_value"] <= 1 for row in rows)


def test_zero_effect_has_unit_p_value():
    report = exploratory_block_sign_flip_sensitivity(
        [0.0] * 12,
        block_lengths=[2, 4],
    )
    assert [row["raw_p_value"] for row in report["block_sensitivity"]] == [1.0, 1.0]


def test_monte_carlo_is_reproducible_for_each_block_length():
    differences = [(-1.0 if index % 3 else 0.5) for index in range(100)]
    first = exploratory_block_sign_flip_sensitivity(
        differences, block_lengths=[2, 3], seed=91,
        exact_block_limit=4, monte_carlo_draws=500,
    )
    second = exploratory_block_sign_flip_sensitivity(
        differences, block_lengths=[2, 3], seed=91,
        exact_block_limit=4, monte_carlo_draws=500,
    )
    assert first == second
    assert all(row["method"] == "monte_carlo" for row in first["block_sensitivity"])


@pytest.mark.parametrize(
    "kwargs",
    [
        {"differences": [], "block_lengths": [2]},
        {"differences": [1.0, float("nan")], "block_lengths": [2]},
        {"differences": [1.0], "block_lengths": []},
        {"differences": [1.0], "block_lengths": [0]},
        {"differences": [1.0], "block_lengths": [1, 1]},
        {"differences": [1.0], "block_lengths": [1], "seed": True},
        {"differences": [1.0], "block_lengths": [1], "monte_carlo_draws": 0},
    ],
)
def test_rejects_invalid_sensitivity_inputs(kwargs):
    with pytest.raises(ValueError):
        exploratory_block_sign_flip_sensitivity(**kwargs)

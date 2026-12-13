from __future__ import annotations

import pytest

from omegaplus_engine.strategy_lab.candidate_generator import generate_candidates


GRID = {
    "decay_days": [30, 60, 90],
    "form_window": [5, 10],
    "home_advantage": [0.2, 0.4],
}


def generate(**overrides):
    values = dict(
        market_id="match_goals_over_2_5",
        grammar_version="grammar-v1",
        code_version="model-v1",
        parameter_grid=GRID,
        seed=17,
    )
    values.update(overrides)
    return generate_candidates(**values)


def test_generation_is_deterministic_and_ids_are_stable():
    first = generate()
    second = generate()
    assert [item.strategy_id for item in first] == [item.strategy_id for item in second]
    assert len(first) == 12


def test_seed_changes_bounded_subset_but_not_candidate_identity():
    first = generate(seed=1, max_candidates=4)
    second = generate(seed=2, max_candidates=4)
    assert {item.strategy_id for item in first} != {item.strategy_id for item in second}
    assert all(item.code_version == "model-v1" for item in first)


def test_duplicate_values_are_deduplicated():
    result = generate(parameter_grid={"decay_days": [30, 30, 60]})
    assert len(result) == 2


@pytest.mark.parametrize(
    "grid",
    [
        {"unapproved_parameter": [1]},
        {"decay_days": [0]},
        {"decay_days": [30.0]},
        {"form_window": [True]},
        {"home_advantage": [float("nan")]},
        {"decay_days": []},
    ],
)
def test_invalid_parameters_fail_closed(grid):
    with pytest.raises(ValueError):
        generate(parameter_grid=grid)


def test_unknown_market_and_candidate_budget_fail_closed():
    with pytest.raises(ValueError, match="unsupported market"):
        generate(market_id="unknown_market")
    with pytest.raises(ValueError, match="max_candidates"):
        generate(max_candidates=65)


def test_generation_does_not_mutate_input_grid():
    original = {"decay_days": [30, 60]}
    snapshot = {"decay_days": [30, 60]}
    generate(parameter_grid=original)
    assert original == snapshot

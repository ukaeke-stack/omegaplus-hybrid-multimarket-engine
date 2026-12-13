"""Deterministic, bounded candidate generation for strategy research.

This module proposes parameter-only candidates. It never executes generated code,
fits a model, evaluates a candidate, or changes a production strategy.
"""
from __future__ import annotations

import itertools
import math
import random
from typing import Any

from .contracts import StrategyCandidate

# Explicit allowlists keep the search grammar narrow and auditable. Extend only
# alongside market-specific validation and tests.
_MARKET_GRAMMARS: dict[str, dict[str, tuple[type, float, float]]] = {
    "match_goals_over_2_5": {
        "decay_days": (int, 7, 180),
        "form_window": (int, 5, 20),
        "home_advantage": (float, 0.0, 1.0),
    },
    "both_teams_to_score": {
        "decay_days": (int, 7, 180),
        "form_window": (int, 5, 20),
        "home_advantage": (float, 0.0, 1.0),
    },
    "match_result_1x2": {
        "decay_days": (int, 7, 180),
        "form_window": (int, 5, 20),
        "home_advantage": (float, 0.0, 1.0),
    },
}
_MAX_GRID_COMBINATIONS = 4096
_MAX_CANDIDATES = 64


def _validate_grid(market_id: str, parameter_grid: dict[str, list[Any]]) -> list[tuple[str, tuple[Any, ...]]]:
    grammar = _MARKET_GRAMMARS.get(market_id)
    if grammar is None:
        raise ValueError(f"unsupported market grammar: {market_id}")
    if not isinstance(parameter_grid, dict) or not parameter_grid:
        raise ValueError("parameter_grid must be a non-empty mapping")

    dimensions: list[tuple[str, tuple[Any, ...]]] = []
    for name in sorted(parameter_grid):
        if name not in grammar:
            raise ValueError(f"parameter is not allowed for {market_id}: {name}")
        values = parameter_grid[name]
        if not isinstance(values, (list, tuple)) or not values:
            raise ValueError(f"{name} must have a non-empty list of values")
        expected_type, minimum, maximum = grammar[name]
        normalized: list[Any] = []
        for value in values:
            if expected_type is int:
                valid_type = type(value) is int
            else:
                valid_type = type(value) is float
            if not valid_type or not math.isfinite(value) or not minimum <= value <= maximum:
                raise ValueError(
                    f"{name} values must be {expected_type.__name__} within [{minimum}, {maximum}]"
                )
            if value not in normalized:
                normalized.append(value)
        dimensions.append((name, tuple(normalized)))

    combinations = math.prod(len(values) for _, values in dimensions)
    if combinations > _MAX_GRID_COMBINATIONS:
        raise ValueError(f"parameter grid exceeds {_MAX_GRID_COMBINATIONS} combinations")
    return dimensions


def generate_candidates(
    *,
    market_id: str,
    grammar_version: str,
    code_version: str,
    parameter_grid: dict[str, list[Any]],
    hypothesis: str = "Evaluate a bounded parameter variation against frozen baselines",
    parent_strategy_id: str | None = None,
    seed: int = 0,
    max_candidates: int = _MAX_CANDIDATES,
) -> tuple[StrategyCandidate, ...]:
    """Return reproducible, deduplicated candidates without evaluating them."""
    if type(seed) is not int:
        raise ValueError("seed must be an integer")
    if type(max_candidates) is not int or not 1 <= max_candidates <= _MAX_CANDIDATES:
        raise ValueError(f"max_candidates must be an integer from 1 to {_MAX_CANDIDATES}")
    if not isinstance(hypothesis, str) or not hypothesis.strip():
        raise ValueError("hypothesis must be a non-empty string")

    dimensions = _validate_grid(market_id, parameter_grid)
    names = [name for name, _ in dimensions]
    value_sets = [values for _, values in dimensions]
    parameter_sets = [dict(zip(names, values)) for values in itertools.product(*value_sets)]

    # Seeded ordering selects a reproducible subset when the grid is larger
    # than the requested candidate budget.
    random.Random(seed).shuffle(parameter_sets)
    candidates: dict[str, StrategyCandidate] = {}
    for parameters in parameter_sets[:max_candidates]:
        candidate = StrategyCandidate.create(
            market_id=market_id,
            grammar_version=grammar_version,
            code_version=code_version,
            hypothesis=hypothesis,
            parameters=parameters,
            parent_strategy_id=parent_strategy_id,
        )
        candidates[candidate.strategy_id] = candidate
    return tuple(candidates[key] for key in sorted(candidates))

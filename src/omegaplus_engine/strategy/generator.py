"""Deterministic candidate generation from a bounded, versioned strategy grammar."""
from __future__ import annotations

from itertools import product
import json
import math
from typing import Mapping, Sequence, Any

from omegaplus_engine.strategy.contracts import StrategyCandidate


_GRAMMAR: dict[str, dict[str, tuple[float | int, ...]]] = {
    "poisson_decay": {
        "half_life_days": (30, 60, 90, 120, 180),
        "prior_strength": (4, 8, 12),
    },
    "dixon_coles_decay": {
        "half_life_days": (30, 60, 90, 120, 180),
        "prior_strength": (4, 8, 12),
        "rho": (-0.10, -0.05, 0.0),
    },
    "poisson_dc_blend": {
        "half_life_days": (60, 90, 120),
        "prior_strength": (4, 8),
        "rho": (-0.10, -0.05, 0.0),
        "poisson_weight": (0.25, 0.5, 0.75),
    },
}

_HYPOTHESES = {
    "poisson_decay": "Venue-split Poisson rates with alternative recency decay and shrinkage.",
    "dixon_coles_decay": "Time-decayed Dixon-Coles scoreline model with low-score dependence adjustment.",
    "poisson_dc_blend": "Blend independent Poisson and Dixon-Coles scoreline distributions.",
}


def _valid_value(name: str, value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    number = float(value)
    if not math.isfinite(number):
        return False
    if name in {"half_life_days", "prior_strength"}:
        return number > 0
    if name == "rho":
        return -0.2 <= number <= 0.2
    if name == "poisson_weight":
        return 0.0 <= number <= 1.0
    return False


def generate_candidates(
    market_id: str,
    code_version: str,
    *,
    parent_strategy_id: str | None = None,
    strategy_families: Sequence[str] | None = None,
    parameter_overrides: Mapping[str, Mapping[str, Sequence[float | int]]] | None = None,
    max_candidates: int = 100,
) -> tuple[StrategyCandidate, ...]:
    """Enumerate a reproducible grid of candidates within the approved grammar.

    Overrides replace a family's parameter values; they cannot add families or
    parameter dimensions. The function rejects a grid larger than the budget
    rather than silently truncating potentially important combinations.
    """
    if isinstance(max_candidates, bool) or not isinstance(max_candidates, int) or max_candidates < 1:
        raise ValueError("max_candidates must be a positive integer")
    families = tuple(strategy_families or tuple(sorted(_GRAMMAR)))
    if not families or len(set(families)) != len(families):
        raise ValueError("strategy_families must be non-empty and unique")
    unknown_families = set(families) - set(_GRAMMAR)
    if unknown_families:
        raise ValueError(f"unsupported strategy families: {', '.join(sorted(unknown_families))}")
    overrides = parameter_overrides or {}
    if set(overrides) - set(families):
        raise ValueError("parameter_overrides contains a family not selected for generation")

    candidates: list[StrategyCandidate] = []
    for family in sorted(families):
        grid = dict(_GRAMMAR[family])
        family_overrides = overrides.get(family, {})
        if set(family_overrides) - set(grid):
            raise ValueError(f"unsupported parameter for {family}")
        for name, values in family_overrides.items():
            if isinstance(values, (str, bytes)) or not values:
                raise ValueError(f"{family}.{name} must have at least one numeric value")
            normalized = tuple(values)
            if any(not _valid_value(name, value) for value in normalized):
                raise ValueError(f"{family}.{name} contains an invalid value")
            if len({_canonical(value) for value in normalized}) != len(normalized):
                raise ValueError(f"{family}.{name} values must be unique")
            grid[name] = normalized
        keys = tuple(sorted(grid))
        dimensions = [tuple(sorted(grid[key], key=_canonical)) for key in keys]
        combinations = 1
        for dimension in dimensions:
            combinations *= len(dimension)
        if len(candidates) + combinations > max_candidates:
            raise ValueError(f"candidate grid exceeds max_candidates={max_candidates}")
        for values in product(*dimensions):
            parameters = dict(zip(keys, values))
            candidates.append(StrategyCandidate(
                market_id=market_id,
                strategy_family=family,
                parameters=parameters,
                code_version=code_version,
                hypothesis=_HYPOTHESES[family],
                parent_strategy_id=parent_strategy_id,
            ))
    return tuple(candidates)


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)

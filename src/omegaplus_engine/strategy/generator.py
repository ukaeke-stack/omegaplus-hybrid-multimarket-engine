"""Deterministic candidate generation from a bounded, versioned strategy grammar."""
from __future__ import annotations

from itertools import product
import json
import math
from typing import Mapping, Sequence, Any

from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.registry import ExperimentRegistry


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
}

_MAX_CANDIDATES = 150
_SUPPORTED_MARKETS = {"over_2_5"}

_HYPOTHESES = {
    "poisson_decay": "Venue-split Poisson rates with alternative recency decay and shrinkage.",
    "dixon_coles_decay": "Time-decayed Dixon-Coles scoreline model with low-score dependence adjustment.",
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
    max_candidates: int = 150,
) -> tuple[StrategyCandidate, ...]:
    """Enumerate a reproducible grid of candidates within the approved grammar.

    Overrides replace a family's parameter values; they cannot add families or
    parameter dimensions. The function rejects a grid larger than the budget
    rather than silently truncating potentially important combinations.
    """
    if market_id not in _SUPPORTED_MARKETS:
        raise ValueError(f"unsupported market_id: {market_id}")
    if (isinstance(max_candidates, bool) or not isinstance(max_candidates, int)
            or not 1 <= max_candidates <= _MAX_CANDIDATES):
        raise ValueError(f"max_candidates must be an integer from 1 to {_MAX_CANDIDATES}")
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

def generate_refined_candidates(
    parent_candidates: Sequence[StrategyCandidate],
    evidence_ranking: Sequence[Mapping[str, Any]],
    code_version: str,
    *,
    max_candidates: int = 150,
) -> tuple[StrategyCandidate, ...]:
    """Explore one-parameter neighbours of candidates with robust cohort evidence.

    A parent is eligible only when its persisted cohort ranking explicitly says
    that paired, family-wise-adjusted Brier and log-loss intervals both beat the
    registered benchmark. This is candidate discovery, not promotion. Mutations
    stay inside the same versioned strategy grammar and are reproducible.
    """
    if not isinstance(code_version, str) or not code_version.strip():
        raise ValueError("code_version must be non-empty")
    if (isinstance(max_candidates, bool) or not isinstance(max_candidates, int)
            or not 1 <= max_candidates <= _MAX_CANDIDATES):
        raise ValueError(f"max_candidates must be an integer from 1 to {_MAX_CANDIDATES}")
    parents = tuple(parent_candidates)
    if not parents or any(not isinstance(item, StrategyCandidate) for item in parents):
        raise ValueError("parent_candidates must contain at least one StrategyCandidate")
    if len({item.candidate_id for item in parents}) != len(parents):
        raise ValueError("parent_candidates must have unique candidate identities")
    market_ids = {item.market_id for item in parents}
    if len(market_ids) != 1 or next(iter(market_ids)) not in _SUPPORTED_MARKETS:
        raise ValueError("parent candidates must share a supported market")
    if isinstance(evidence_ranking, (str, bytes)) or not evidence_ranking:
        raise ValueError("evidence_ranking must contain registered ranking rows")

    eligible: dict[str, tuple[int, StrategyCandidate]] = {}
    seen_ranks: set[int] = set()
    seen_candidate_ids: set[str] = set()
    parent_by_id = {item.candidate_id: item for item in parents}
    for row in evidence_ranking:
        if not isinstance(row, Mapping):
            raise ValueError("each evidence ranking row must be a mapping")
        candidate_id = row.get("candidate_id")
        rank = row.get("rank")
        robust = row.get("beats_benchmark_on_both_metrics_with_adjusted_intervals")
        if not isinstance(candidate_id, str) or not candidate_id.strip():
            raise ValueError("ranking rows require a candidate_id")
        if candidate_id in seen_candidate_ids:
            raise ValueError("ranking candidate IDs must be unique")
        seen_candidate_ids.add(candidate_id)
        if isinstance(rank, bool) or not isinstance(rank, int) or rank < 1:
            raise ValueError("ranking rows require a positive integer rank")
        if rank in seen_ranks:
            raise ValueError("ranking ranks must be unique")
        seen_ranks.add(rank)
        if not isinstance(robust, bool):
            raise ValueError("ranking rows require an explicit robust interval decision")
        if candidate_id not in parent_by_id:
            raise ValueError("ranking row references a candidate outside parent_candidates")
        if robust:
            eligible[candidate_id] = (rank, parent_by_id[candidate_id])

    generated: list[tuple[int, str, StrategyCandidate]] = []
    for candidate_id, (rank, parent) in sorted(eligible.items(), key=lambda item: (item[1][0], item[0])):
        grammar = _GRAMMAR.get(parent.strategy_family)
        if grammar is None:
            raise ValueError("parent strategy family is not in the approved grammar")
        parameters = dict(parent.parameters)
        if set(parameters) != set(grammar):
            raise ValueError("parent parameters do not match the approved strategy grammar")
        for name, current in sorted(parameters.items()):
            if not _valid_value(name, current):
                raise ValueError(f"parent parameter {name} is outside the approved grammar")
            for alternative in sorted(grammar[name], key=_canonical):
                if _canonical(alternative) == _canonical(current):
                    continue
                mutated = dict(parameters)
                mutated[name] = alternative
                child = StrategyCandidate(
                    market_id=parent.market_id,
                    strategy_family=parent.strategy_family,
                    parameters=mutated,
                    code_version=code_version,
                    hypothesis=(
                        f"One-parameter refinement of robustly evaluated parent "
                        f"{parent.candidate_id}; only {name} changed."
                    ),
                    parent_strategy_id=parent.candidate_id,
                )
                generated.append((rank, candidate_id, child))

    generated.sort(key=lambda item: (
        item[0], item[1], item[2].strategy_family,
        _canonical(item[2].parameters), item[2].candidate_id,
    ))
    candidates = tuple(item[2] for item in generated)
    unique = {item.candidate_id: item for item in candidates}
    if len(unique) != len(candidates):
        raise ValueError("refinement generated duplicate candidate identities")
    if len(candidates) > max_candidates:
        raise ValueError(f"refined candidate set exceeds max_candidates={max_candidates}")
    return candidates



def generate_refined_candidates_from_registry(
    registry: ExperimentRegistry,
    experiment_ids: Sequence[str],
    parent_candidates: Sequence[StrategyCandidate],
    code_version: str,
    *,
    max_candidates: int = 150,
) -> tuple[StrategyCandidate, ...]:
    """Generate refinements only from integrity-checked persisted cohort evidence."""
    if not isinstance(registry, ExperimentRegistry):
        raise ValueError("registry must be an ExperimentRegistry")
    ranking = registry.get_verified_cohort_ranking(tuple(experiment_ids))
    return generate_refined_candidates(
        parent_candidates, ranking, code_version, max_candidates=max_candidates
    )

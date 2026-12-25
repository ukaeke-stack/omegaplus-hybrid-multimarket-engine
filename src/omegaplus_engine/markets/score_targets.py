"""Outcome-label derivation for score-settled football markets.

This module derives research targets only. It does not discover provider offers,
predict outcomes, assert that a source is licensed, or authorize production use.
The supported settlement contract is explicitly full-time regulation time
(90 minutes plus stoppage time, excluding extra time and penalties).
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


SUPPORTED_PERIOD = "full_time"
SUPPORTED_SETTLEMENT = "90_minutes_plus_stoppage_no_extra_time"
SUPPORTED_EVENT_SCOPE = "match"


@dataclass(frozen=True, slots=True)
class ScoreMarketContract:
    family: str
    selection: str
    period: str = SUPPORTED_PERIOD
    settlement_rules: str = SUPPORTED_SETTLEMENT
    event_scope: str = SUPPORTED_EVENT_SCOPE
    line: str | None = None


@dataclass(frozen=True, slots=True)
class ScoreMarketTarget:
    contract: ScoreMarketContract
    home_goals: int
    away_goals: int
    target: bool


def _score(value: object, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{field} must be a non-negative integer")
    return value


def _half_goal_line(value: str | None) -> Decimal:
    if value is None or not isinstance(value, str) or not value.strip():
        raise ValueError("total-goals markets require a numeric line")
    try:
        line = Decimal(value.strip())
    except InvalidOperation as exc:
        raise ValueError("total-goals line must be a finite half-goal value") from exc
    if not line.is_finite() or line < 0 or line % 1 != Decimal("0.5"):
        raise ValueError("only finite half-goal lines are supported by this settlement adapter")
    return line


def derive_score_market_target(
    contract: ScoreMarketContract,
    *,
    home_goals: int,
    away_goals: int,
) -> ScoreMarketTarget:
    """Derive one binary label from a verified full-time score and exact contract.

    Market-specific labels are returned separately; callers must never insert
    these post-match labels into model-input feature snapshots.
    """
    if not isinstance(contract, ScoreMarketContract):
        raise ValueError("contract must be a ScoreMarketContract")
    home = _score(home_goals, "home_goals")
    away = _score(away_goals, "away_goals")
    if contract.event_scope != SUPPORTED_EVENT_SCOPE:
        raise ValueError("unsupported event scope")
    if contract.period != SUPPORTED_PERIOD:
        raise ValueError("unsupported period; extra-time or partial-period labels are not inferred")
    if contract.settlement_rules != SUPPORTED_SETTLEMENT:
        raise ValueError("unsupported settlement rules")
    family = contract.family
    selection = contract.selection
    if family == "total_goals_over_under":
        line = _half_goal_line(contract.line)
        if selection not in {"over", "under"}:
            raise ValueError("total-goals selection must be over or under")
        total = Decimal(home + away)
        outcome = total > line if selection == "over" else total < line
    elif family == "both_teams_to_score":
        if contract.line is not None:
            raise ValueError("BTTS contracts must not contain a line")
        if selection not in {"yes", "no"}:
            raise ValueError("BTTS selection must be yes or no")
        outcome = (home > 0 and away > 0)
        if selection == "no":
            outcome = not outcome
    elif family == "match_result":
        if contract.line is not None:
            raise ValueError("match-result contracts must not contain a line")
        if selection not in {"home", "draw", "away"}:
            raise ValueError("match-result selection must be home, draw, or away")
        outcome = (
            home > away if selection == "home"
            else home == away if selection == "draw"
            else away > home
        )
    elif family == "double_chance":
        if contract.line is not None:
            raise ValueError("double-chance contracts must not contain a line")
        if selection not in {"home_or_draw", "away_or_draw", "home_or_away"}:
            raise ValueError("unsupported double-chance selection")
        outcome = (
            (home >= away) if selection == "home_or_draw"
            else (away >= home) if selection == "away_or_draw"
            else home != away
        )
    else:
        raise ValueError(f"score-derived market family is not supported: {family}")
    return ScoreMarketTarget(
        contract=contract, home_goals=home, away_goals=away, target=bool(outcome)
    )


@dataclass(frozen=True, slots=True)
class MarketTargetLabel:
    """One post-match label keyed to a fixture and exact market contract."""

    match_id: str
    contract: ScoreMarketContract
    target: bool


def derive_score_market_targets(
    examples: Sequence[object],
    *,
    contracts: tuple[ScoreMarketContract, ...],
) -> tuple[MarketTargetLabel, ...]:
    """Derive independent market labels from completed-score feature examples.

    Only fixture identity and final scores are read. Pre-match feature values
    are not modified, and labels are returned in a separate collection.
    """
    if not isinstance(contracts, tuple) or not contracts:
        raise ValueError("contracts must be a non-empty tuple")
    if len(set(contracts)) != len(contracts):
        raise ValueError("duplicate market contracts are not allowed")
    if not examples:
        raise ValueError("examples must not be empty")
    labels: list[MarketTargetLabel] = []
    seen_ids: set[str] = set()
    for index, example in enumerate(examples):
        try:
            match_id = example.match_id
            home_goals = example.home_goals
            away_goals = example.away_goals
        except AttributeError as exc:
            raise ValueError(f"examples[{index}] is missing fixture identity or final scores") from exc
        if not isinstance(match_id, str) or not match_id.strip():
            raise ValueError(f"examples[{index}].match_id must be non-empty")
        if match_id in seen_ids:
            raise ValueError(f"duplicate fixture id in target examples: {match_id}")
        seen_ids.add(match_id)
        for contract in contracts:
            outcome = derive_score_market_target(
                contract, home_goals=home_goals, away_goals=away_goals
            )
            labels.append(MarketTargetLabel(
                match_id=match_id, contract=contract, target=outcome.target
            ))
    return tuple(labels)

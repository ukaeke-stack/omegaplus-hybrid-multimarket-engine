"""Fail-closed exposure checks for paper-only portfolio simulations.

No stake sizing recommendation or live execution is performed here.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Sequence


def _amount(value: Decimal | str | int | float, field: str) -> Decimal:
    if isinstance(value, bool):
        raise ValueError(f"{field} must be a finite positive amount")
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field} must be a finite positive amount") from None
    if not amount.is_finite() or amount <= 0:
        raise ValueError(f"{field} must be a finite positive amount")
    return amount


def _fraction(value: Decimal | str | int | float, field: str) -> Decimal:
    try:
        result = value if isinstance(value, Decimal) else Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise ValueError(f"{field} must be between 0 and 1") from None
    if not result.is_finite() or not Decimal("0") <= result <= Decimal("1"):
        raise ValueError(f"{field} must be between 0 and 1")
    return result


@dataclass(frozen=True, slots=True)
class RiskPosition:
    position_id: str
    match_id: str
    market_id: str
    correlation_group: str
    stake: Decimal

    def __post_init__(self) -> None:
        for field in ("position_id", "match_id", "market_id", "correlation_group"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{field} must be a non-empty string")
        object.__setattr__(self, "stake", _amount(self.stake, "stake"))


@dataclass(frozen=True, slots=True)
class PaperRiskPolicy:
    bankroll: Decimal
    max_single_stake_fraction: Decimal = Decimal("0.01")
    max_match_exposure_fraction: Decimal = Decimal("0.03")
    max_correlation_exposure_fraction: Decimal = Decimal("0.05")
    max_total_exposure_fraction: Decimal = Decimal("0.10")
    max_drawdown_fraction: Decimal = Decimal("0.20")

    def __post_init__(self) -> None:
        object.__setattr__(self, "bankroll", _amount(self.bankroll, "bankroll"))
        for field in ("max_single_stake_fraction", "max_match_exposure_fraction",
                      "max_correlation_exposure_fraction", "max_total_exposure_fraction",
                      "max_drawdown_fraction"):
            object.__setattr__(self, field, _fraction(getattr(self, field), field))


def evaluate_paper_exposure(
    existing_positions: Sequence[RiskPosition],
    proposed: RiskPosition,
    policy: PaperRiskPolicy,
    *,
    current_bankroll: Decimal | str | int | float,
    peak_bankroll: Decimal | str | int | float,
) -> dict:
    """Check a proposed paper position against fixed exposure/drawdown limits."""
    if not isinstance(policy, PaperRiskPolicy) or not isinstance(proposed, RiskPosition):
        raise ValueError("policy and proposed position must use the typed paper-risk contracts")
    if not isinstance(existing_positions, (tuple, list)) or any(
        not isinstance(position, RiskPosition) for position in existing_positions
    ):
        raise ValueError("existing_positions must contain only RiskPosition records")
    positions = list(existing_positions)
    identifiers = [p.position_id for p in positions]
    if len(identifiers) != len(set(identifiers)):
        raise ValueError("existing paper portfolio contains duplicate position IDs")
    if proposed.position_id in identifiers:
        raise ValueError("position_id already exists in the paper portfolio")
    current = _amount(current_bankroll, "current_bankroll")
    peak = _amount(peak_bankroll, "peak_bankroll")
    if current > peak:
        raise ValueError("current_bankroll cannot exceed peak_bankroll")
    drawdown = (peak - current) / peak
    all_positions = positions + [proposed]
    total = sum((p.stake for p in all_positions), Decimal("0"))
    match_total = sum((p.stake for p in all_positions if p.match_id == proposed.match_id), Decimal("0"))
    correlated_total = sum((p.stake for p in all_positions if p.correlation_group == proposed.correlation_group), Decimal("0"))
    limits = {
        "single_stake": policy.bankroll * policy.max_single_stake_fraction,
        "match_exposure": policy.bankroll * policy.max_match_exposure_fraction,
        "correlation_exposure": policy.bankroll * policy.max_correlation_exposure_fraction,
        "total_exposure": policy.bankroll * policy.max_total_exposure_fraction,
        "drawdown": policy.max_drawdown_fraction,
    }
    violations = []
    if proposed.stake > limits["single_stake"]:
        violations.append("single_stake_limit_exceeded")
    if match_total > limits["match_exposure"]:
        violations.append("match_exposure_limit_exceeded")
    if correlated_total > limits["correlation_exposure"]:
        violations.append("correlation_exposure_limit_exceeded")
    if total > limits["total_exposure"]:
        violations.append("total_exposure_limit_exceeded")
    if drawdown > limits["drawdown"]:
        violations.append("drawdown_limit_exceeded")
    payload = {
        "paper_only": True, "accepted": not violations,
        "proposed_position_id": proposed.position_id,
        "bankroll": str(policy.bankroll), "current_bankroll": str(current),
        "peak_bankroll": str(peak), "drawdown_fraction": str(drawdown),
        "proposed_stake": str(proposed.stake), "total_exposure": str(total),
        "match_exposure": str(match_total), "correlation_exposure": str(correlated_total),
        "limits": {key: str(value) for key, value in limits.items()},
        "correlation_basis": "caller_assigned_group; not statistically inferred",
        "violations": violations, "execution_authorized": False,
        "stake_recommendation": False,
    }
    payload["check_fingerprint"] = "sha256:" + hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    return payload

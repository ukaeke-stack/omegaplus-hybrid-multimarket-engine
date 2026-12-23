"""Sport-scoped market bindings with explicit line and lifecycle validation.

This layer connects sport domain definitions to market contracts without
assuming that similarly named markets have identical rules across sports.
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any

from omegaplus_engine.markets.catalog import get_market
from omegaplus_engine.sports.catalog import get_sport


_LINE_REQUIRED_FAMILIES = frozenset({
    "shots_total",
    "shots_on_target",
    "team_shots",
    "team_shots_on_target",
    "team_shots_half",
})


def _normalise_line(value: Decimal | int | str | None) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, bool) or isinstance(value, float):
        raise ValueError("line must be Decimal, integer or decimal string; float is not accepted")
    try:
        line = value if isinstance(value, Decimal) else Decimal(value)
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise ValueError("line must be a finite decimal number") from exc
    if not line.is_finite():
        raise ValueError("line must be a finite decimal number")
    return line


@dataclass(frozen=True, slots=True)
class SportMarketBinding:
    """A sport-scoped market-family contract; planned bindings cannot forecast."""

    sport_id: str
    market_family: str
    market_id: str | None = None
    line: Decimal | int | str | None = None

    def __post_init__(self) -> None:
        sport = get_sport(self.sport_id)
        if self.market_family not in sport.market_families:
            raise ValueError(
                f"Market family {self.market_family!r} is not supported by sport {self.sport_id!r}"
            )
        normalised_line = _normalise_line(self.line)
        if self.market_family in _LINE_REQUIRED_FAMILIES and normalised_line is None:
            raise ValueError(f"market family {self.market_family!r} requires an explicit offer line")
        if self.market_family not in _LINE_REQUIRED_FAMILIES and normalised_line is not None:
            raise ValueError(f"market family {self.market_family!r} does not accept a line field")
        if self.market_id is not None:
            market = get_market(self.market_id)
            if market.family != self.market_family:
                raise ValueError(
                    f"Market {self.market_id!r} belongs to family {market.family!r}, "
                    f"not {self.market_family!r}"
                )
            if self.sport_id != "football":
                raise ValueError(
                    "Exact market IDs currently exist only in the football market catalogue"
                )
        object.__setattr__(self, "line", normalised_line)

    @property
    def status(self) -> str:
        """Research only when both the sport and exact market are research-enabled."""
        sport = get_sport(self.sport_id)
        if sport.status != "research" or self.market_id is None:
            return "planned"
        return "research" if get_market(self.market_id).status == "research" else "planned"

    @property
    def forecast_enabled(self) -> bool:
        return self.status == "research"


def bind_sport_market(
    sport_id: str,
    market_family: str,
    *,
    market_id: str | None = None,
    line: Decimal | int | str | None = None,
) -> SportMarketBinding:
    """Build and validate an explicit sport/market binding."""
    return SportMarketBinding(
        sport_id=sport_id,
        market_family=market_family,
        market_id=market_id,
        line=line,
    )

"""Central sport/market compatibility and lifecycle gate.

Catalogue membership alone does not authorize a sport-market pair. This
contract checks sport family compatibility and distinguishes research-ready
pairs from planned pairs. It does not claim live-serving approval.
"""
from __future__ import annotations

from dataclasses import dataclass

from omegaplus_engine.markets.catalog import MarketDefinition, get_market
from omegaplus_engine.sports.catalog import SportDefinition, get_sport


@dataclass(frozen=True, slots=True)
class SportMarketCapability:
    sport: SportDefinition
    market: MarketDefinition

    @property
    def family_compatible(self) -> bool:
        return self.market.family in self.sport.market_families

    @property
    def research_eligible(self) -> bool:
        return (
            self.family_compatible
            and self.sport.status == "research"
            and self.market.status == "research"
        )

    @property
    def live_serving_approved(self) -> bool:
        # The current catalog has no operational/production lifecycle state.
        # Research and planned must never be interpreted as live approval.
        return False


def resolve_sport_market(sport_id: str, market_id: str) -> SportMarketCapability:
    """Resolve a pair and reject incompatible sport/market families."""
    sport = get_sport(sport_id)
    market = get_market(market_id)
    capability = SportMarketCapability(sport=sport, market=market)
    if not capability.family_compatible:
        raise ValueError(
            f"market {market_id!r} (family {market.family!r}) is not supported "
            f"by sport {sport_id!r}"
        )
    return capability


def require_research_eligible_market(sport_id: str, market_id: str) -> SportMarketCapability:
    """Allow only compatible research-stage pairs; planned pairs fail closed."""
    capability = resolve_sport_market(sport_id, market_id)
    if not capability.research_eligible:
        raise ValueError(
            f"sport-market pair {sport_id!r}/{market_id!r} is not research-eligible"
        )
    return capability

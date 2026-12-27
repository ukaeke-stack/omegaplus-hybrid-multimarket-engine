"""Sport-neutral domain contracts and catalogue."""

from omegaplus_engine.sports.catalog import SportDefinition, SportRegistry, get_sport, list_sports
from omegaplus_engine.sports.identity import CanonicalEntityIdentity, EntityMapping, ProviderEntityReference
from omegaplus_engine.sports.market_binding import SportMarketBinding, bind_sport_market

__all__ = [
    "SportDefinition", "SportRegistry", "get_sport", "list_sports",
    "CanonicalEntityIdentity", "EntityMapping", "ProviderEntityReference",
    "SportMarketBinding", "bind_sport_market",
]

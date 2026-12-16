"""Governed bookmaker-odds ingestion contracts.

Odds records are evidence inputs only. This package does not place bets.
"""

from omegaplus_engine.odds.quotes import OddsQuote

__all__ = ["OddsQuote"]

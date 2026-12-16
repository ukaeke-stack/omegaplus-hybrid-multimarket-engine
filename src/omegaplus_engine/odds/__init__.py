"""Governed bookmaker-odds ingestion contracts and storage."""

from omegaplus_engine.odds.ledger import OddsQuoteLedger
from omegaplus_engine.odds.quotes import OddsQuote

__all__ = ["OddsQuote", "OddsQuoteLedger"]

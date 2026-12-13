"""Compatibility imports for the canonical archived forecast CSV contract.

New code should import from :mod:`omegaplus_engine.data.archived_forecasts`.
This module intentionally exposes aliases only; it does not define a second,
weaker schema that could silently discard source provenance.
"""
from omegaplus_engine.data.archived_forecasts import (
    REQUIRED_COLUMNS,
    load_archived_forecasts_csv,
    parse_archived_forecast_rows,
)

parse_forecast_rows = parse_archived_forecast_rows
load_forecasts_csv = load_archived_forecasts_csv

__all__ = [
    "REQUIRED_COLUMNS",
    "load_archived_forecasts_csv",
    "load_forecasts_csv",
    "parse_archived_forecast_rows",
    "parse_forecast_rows",
]

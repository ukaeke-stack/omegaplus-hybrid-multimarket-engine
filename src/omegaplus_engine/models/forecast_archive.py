"""Strict CSV ingestion for archived point-in-time expected-goals forecasts.

Forecast rows are not reconstructed from final results. Their timestamps and
rates must be archived at prediction time; the rho fitter validates each row
against its paired result kickoff and evaluation cutoff.
"""
from __future__ import annotations

import csv
import math
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from omegaplus_engine.models.dixon_coles_rho import HistoricalGoalForecast

REQUIRED_COLUMNS = (
    "match_id",
    "source",
    "source_record_id",
    "archive_retrieved_at_utc",
    "forecast_generated_at_utc",
    "model_fit_cutoff_utc",
    "home_expected_goals",
    "away_expected_goals",
)


def _timestamp(value: str, field: str, line: int) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"line {line}: {field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"line {line}: {field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def _rate(value: str, field: str, line: int) -> float:
    try:
        parsed = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"line {line}: {field} must be a finite positive number") from exc
    if not math.isfinite(parsed) or parsed <= 0:
        raise ValueError(f"line {line}: {field} must be a finite positive number")
    return parsed


def parse_forecast_rows(rows: Iterable[dict[str, str]]) -> list[HistoricalGoalForecast]:
    """Parse archived forecasts without synthesizing or repairing provenance."""
    forecasts = []
    seen: set[str] = set()
    for line, row in enumerate(rows, start=2):
        values = {key: (row.get(key) or "").strip() for key in REQUIRED_COLUMNS}
        missing = [key for key, value in values.items() if not value]
        if missing:
            raise ValueError(f"line {line}: missing required value(s): {', '.join(missing)}")
        match_id = values["match_id"]
        if match_id in seen:
            raise ValueError(f"line {line}: duplicate forecast match_id {match_id!r}")
        seen.add(match_id)
        generated = _timestamp(values["forecast_generated_at_utc"], "forecast_generated_at_utc", line)
        archive_retrieved = _timestamp(values["archive_retrieved_at_utc"], "archive_retrieved_at_utc", line)
        if archive_retrieved < generated:
            raise ValueError(f"line {line}: archive_retrieved_at_utc must not precede forecast generation")
        fit_cutoff = _timestamp(values["model_fit_cutoff_utc"], "model_fit_cutoff_utc", line)
        if fit_cutoff > generated:
            raise ValueError(f"line {line}: model_fit_cutoff_utc must not follow forecast generation")
        forecasts.append(HistoricalGoalForecast(
            match_id=match_id,
            forecast_generated_at_utc=generated,
            source=values["source"],
            source_record_id=values["source_record_id"],
            archive_retrieved_at_utc=archive_retrieved,
            model_fit_cutoff_utc=fit_cutoff,
            home_expected_goals=_rate(values["home_expected_goals"], "home_expected_goals", line),
            away_expected_goals=_rate(values["away_expected_goals"], "away_expected_goals", line),
        ))
    return forecasts


def load_forecasts_csv(path: str | Path) -> list[HistoricalGoalForecast]:
    """Load a UTF-8 CSV using the archived forecast provenance contract."""
    source_path = Path(path)
    with source_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("CSV is empty or has no header")
        missing = sorted(set(REQUIRED_COLUMNS) - set(reader.fieldnames))
        if missing:
            raise ValueError(f"CSV is missing required column(s): {', '.join(missing)}")
        forecasts = parse_forecast_rows(reader)
    if not forecasts:
        raise ValueError("CSV contains no archived forecasts")
    return forecasts

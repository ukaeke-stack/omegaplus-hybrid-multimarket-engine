"""Strict CSV ingestion for archived pre-match expected-goals forecasts.

The importer preserves source identifiers and archive retrieval timestamps on
each forecast record. It validates syntax and point-in-time ordering only;
source authenticity and feature provenance require separate verification.
"""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

from omegaplus_engine.models.dixon_coles_rho import HistoricalGoalForecast
from omegaplus_engine.models.poisson import _validate_rate

REQUIRED_COLUMNS = (
    "match_id",
    "forecast_generated_at_utc",
    "model_fit_cutoff_utc",
    "home_expected_goals",
    "away_expected_goals",
    "source",
    "source_record_id",
    "archive_retrieved_at_utc",
)


def _timestamp(value: str, field: str, line_number: int) -> datetime:
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError(f"line {line_number}: {field} must be a valid ISO-8601 timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ValueError(f"line {line_number}: {field} must include a timezone")
    return parsed.astimezone(timezone.utc)


def parse_archived_forecast_rows(
    rows: Iterable[dict[str, str]],
) -> list[HistoricalGoalForecast]:
    """Parse strict, uniquely identified archived forecast rows."""
    forecasts: list[HistoricalGoalForecast] = []
    seen_ids: set[str] = set()

    for line_number, row in enumerate(rows, start=2):
        values = {key: (row.get(key) or "").strip() for key in REQUIRED_COLUMNS}
        missing = [key for key, value in values.items() if not value]
        if missing:
            raise ValueError(
                f"line {line_number}: missing required value(s): {', '.join(missing)}"
            )

        match_id = values["match_id"]
        if match_id in seen_ids:
            raise ValueError(f"line {line_number}: duplicate match_id {match_id!r}")
        seen_ids.add(match_id)

        generated = _timestamp(values["forecast_generated_at_utc"], "forecast_generated_at_utc", line_number)
        model_cutoff = _timestamp(values["model_fit_cutoff_utc"], "model_fit_cutoff_utc", line_number)
        archived = _timestamp(values["archive_retrieved_at_utc"], "archive_retrieved_at_utc", line_number)
        if model_cutoff > generated:
            raise ValueError(f"line {line_number}: model_fit_cutoff_utc follows forecast generation")
        if archived < generated:
            raise ValueError(f"line {line_number}: archive_retrieved_at_utc precedes forecast generation")

        try:
            home_rate = _validate_rate(values["home_expected_goals"], "home_expected_goals")
            away_rate = _validate_rate(values["away_expected_goals"], "away_expected_goals")
        except (TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"line {line_number}: invalid expected-goals rate: {exc}") from exc

        forecasts.append(HistoricalGoalForecast(
            match_id=match_id,
            forecast_generated_at_utc=generated,
            model_fit_cutoff_utc=model_cutoff,
            home_expected_goals=home_rate,
            away_expected_goals=away_rate,
            source=values["source"],
            source_record_id=values["source_record_id"],
            archive_retrieved_at_utc=archived,
        ))

    return forecasts


def load_archived_forecasts_csv(path: str | Path) -> list[HistoricalGoalForecast]:
    """Load a UTF-8 CSV using the archived forecast v1 column contract."""
    source_path = Path(path)
    with source_path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("CSV is empty or has no header")
        missing_columns = sorted(set(REQUIRED_COLUMNS) - set(reader.fieldnames))
        if missing_columns:
            raise ValueError(
                f"CSV is missing required column(s): {', '.join(missing_columns)}"
            )
        forecasts = parse_archived_forecast_rows(reader)
    if not forecasts:
        raise ValueError("CSV contains no archived forecast records")
    return forecasts

from datetime import datetime, timezone

import pytest

from omegaplus_engine.models.forecast_archive import parse_forecast_rows

UTC = timezone.utc


def row(**overrides):
    values = {
        "match_id": "m-1",
        "forecast_generated_at_utc": "2025-01-01T10:00:00Z",
        "model_fit_cutoff_utc": "2024-12-31T00:00:00Z",
        "home_expected_goals": "1.45",
        "away_expected_goals": "0.92",
        "source": "archive-provider",
        "source_record_id": "record-m-1",
        "archive_retrieved_at_utc": "2025-01-01T10:05:00Z",
    }
    values.update(overrides)
    return values


def test_parses_archived_forecast_and_preserves_full_provenance():
    result = parse_forecast_rows([row()])[0]
    assert result.match_id == "m-1"
    assert result.forecast_generated_at_utc == datetime(2025, 1, 1, 10, tzinfo=UTC)
    assert result.model_fit_cutoff_utc == datetime(2024, 12, 31, tzinfo=UTC)
    assert result.home_expected_goals == 1.45
    assert result.away_expected_goals == 0.92
    assert result.source == "archive-provider"
    assert result.source_record_id == "record-m-1"
    assert result.archive_retrieved_at_utc == datetime(2025, 1, 1, 10, 5, tzinfo=UTC)


def test_rejects_missing_provenance_and_duplicate_match_ids():
    with pytest.raises(ValueError, match="missing required"):
        parse_forecast_rows([row(model_fit_cutoff_utc="")])
    with pytest.raises(ValueError, match="duplicate match_id"):
        parse_forecast_rows([row(), row(source_record_id="record-m-1-copy")])


@pytest.mark.parametrize("field,value", [
    ("forecast_generated_at_utc", "2025-01-01T10:00:00"),
    ("model_fit_cutoff_utc", "2025-01-02T00:00:00Z"),
    ("archive_retrieved_at_utc", "2025-01-01T10:04:00Z"),
    ("home_expected_goals", "nan"),
    ("away_expected_goals", "0"),
])
def test_rejects_invalid_timestamp_order_or_rates(field, value):
    with pytest.raises(ValueError):
        parse_forecast_rows([row(**{field: value})])

from datetime import timezone

import pytest

from omegaplus_engine.data.archived_forecasts import (
    REQUIRED_COLUMNS,
    load_archived_forecasts_csv,
    parse_archived_forecast_rows,
)


def row(**overrides):
    values = {
        "match_id": "fixture-001",
        "forecast_generated_at_utc": "2025-08-01T14:00:00Z",
        "model_fit_cutoff_utc": "2025-07-31T23:00:00Z",
        "home_expected_goals": "1.45",
        "away_expected_goals": "1.05",
        "source": "model-archive-v1",
        "source_record_id": "forecast-0001",
        "archive_retrieved_at_utc": "2025-08-01T14:05:00Z",
    }
    values.update(overrides)
    return values


def test_parses_forecast_and_preserves_archive_provenance():
    forecast = parse_archived_forecast_rows([row()])[0]
    assert forecast.match_id == "fixture-001"
    assert forecast.forecast_generated_at_utc.tzinfo == timezone.utc
    assert forecast.home_expected_goals == 1.45
    assert forecast.source == "model-archive-v1"
    assert forecast.source_record_id == "forecast-0001"
    assert forecast.archive_retrieved_at_utc.isoformat() == "2025-08-01T14:05:00+00:00"


def test_rejects_duplicate_match_ids_and_missing_provenance():
    with pytest.raises(ValueError, match="duplicate match_id"):
        parse_archived_forecast_rows([row(), row(source_record_id="forecast-0002")])
    with pytest.raises(ValueError, match="source_record_id"):
        parse_archived_forecast_rows([row(source_record_id="")])


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("forecast_generated_at_utc", "2025-08-01T14:00:00", "must include a timezone"),
        ("model_fit_cutoff_utc", "2025-08-02T00:00:00Z", "follows forecast generation"),
        ("archive_retrieved_at_utc", "2025-08-01T13:59:00Z", "precedes forecast generation"),
        ("home_expected_goals", "nan", "invalid expected-goals rate"),
        ("away_expected_goals", "0", "invalid expected-goals rate"),
    ],
)
def test_rejects_invalid_timestamps_and_rates(field, value, message):
    with pytest.raises(ValueError, match=message):
        parse_archived_forecast_rows([row(**{field: value})])


def test_csv_loader_requires_schema_and_nonempty_records(tmp_path):
    path = tmp_path / "forecasts.csv"
    path.write_text("match_id,forecast_generated_at_utc\nfixture-001,2025-08-01T14:00:00Z\n")
    with pytest.raises(ValueError, match="missing required column"):
        load_archived_forecasts_csv(path)

    path.write_text(",".join(REQUIRED_COLUMNS) + "\n")
    with pytest.raises(ValueError, match="no archived forecast records"):
        load_archived_forecasts_csv(path)

    path.write_text(",".join(REQUIRED_COLUMNS) + "\n" + ",".join(row()[key] for key in REQUIRED_COLUMNS) + "\n")
    loaded = load_archived_forecasts_csv(path)
    assert len(loaded) == 1
    assert loaded[0].source_record_id == "forecast-0001"

import pytest

from omegaplus_engine.learning.temporal_over25_calibration import (
    evaluate_temporal_over25_calibration,
)


def sample_rows():
    rows = []
    for competition in ("league-a-2026", "league-b-2026"):
        for window in range(4):
            for offset in range(30):
                index = window * 30 + offset
                target = index % 2
                rows.append({
                    "fixture_id": f"{competition}-{index:03d}",
                    "competition_season_id": competition,
                    "kickoff_utc": ["2026-01-01", "2026-01-31", "2026-03-02", "2026-04-01"][window] + "T12:00:00Z",
                    "target_over_2_5": target,
                    "probability": 0.75 if target else 0.25,
                })
    return rows


def test_temporal_calibration_is_deterministic_and_market_scoped():
    first = evaluate_temporal_over25_calibration(sample_rows(), window_days=30)
    second = evaluate_temporal_over25_calibration(sample_rows(), window_days=30)
    assert first == second
    assert first["market"] == "over_2_5_total_match_goals"
    assert first["sample_size"] == 240
    assert first["competition_season_count"] == 2
    assert len(first["window_reports"]) == 8
    assert all(item["status"] == "evaluated" for item in first["window_reports"])
    assert len(first["adjacent_window_changes"]) == 6
    assert first["forecasting_authorized"] is False
    assert first["production_authorized"] is False


def test_input_order_and_timezone_offsets_are_canonicalized():
    data = sample_rows()
    first = evaluate_temporal_over25_calibration(data, window_days=30)
    reversed_report = evaluate_temporal_over25_calibration(
        list(reversed(data)), window_days=30
    )
    assert first == reversed_report
    shifted = [dict(row, kickoff_utc=row["kickoff_utc"].replace("Z", "+00:00"))
               for row in data]
    assert first == evaluate_temporal_over25_calibration(shifted, window_days=30)


def test_retains_underpowered_and_single_class_windows_as_not_evaluable():
    data = sample_rows()
    data = [row for row in data if not row["fixture_id"].endswith("-000")]
    for row in data:
        if row["competition_season_id"] == "league-a-2026":
            row["target_over_2_5"] = 1
    report = evaluate_temporal_over25_calibration(
        data, window_days=30, minimum_group_size=30
    )
    statuses = [row for row in report["window_reports"]
                if row["competition_season_id"] == "league-a-2026"]
    assert any(row["status"] == "not_evaluable" for row in statuses)


def test_rejects_duplicate_ids_bad_timestamps_targets_and_probabilities():
    data = sample_rows()
    data[1]["fixture_id"] = data[0]["fixture_id"]
    with pytest.raises(ValueError, match="duplicate fixture_id"):
        evaluate_temporal_over25_calibration(data)
    data = sample_rows()
    data[0]["kickoff_utc"] = "2026-01-01T12:00:00"
    with pytest.raises(ValueError, match="timezone"):
        evaluate_temporal_over25_calibration(data)
    data = sample_rows()
    data[0]["target_over_2_5"] = True
    with pytest.raises(ValueError, match="integer 0 or 1"):
        evaluate_temporal_over25_calibration(data)
    data = sample_rows()
    data[0]["probability"] = float("inf")
    with pytest.raises(ValueError, match="finite probability"):
        evaluate_temporal_over25_calibration(data)


def test_rejects_invalid_configuration():
    with pytest.raises(ValueError, match="window_days"):
        evaluate_temporal_over25_calibration(sample_rows(), window_days=0)
    with pytest.raises(ValueError, match="minimum_group_size"):
        evaluate_temporal_over25_calibration(sample_rows(), minimum_group_size=1)
    with pytest.raises(ValueError, match="bin_count"):
        evaluate_temporal_over25_calibration(sample_rows(), bin_count=1)

from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.point_in_time_feature_audit import audit_point_in_time_features


def make_manifest(role, prefix, count, start, end, cutoff, created):
    rows = []
    for i in range(count):
        kickoff = start + timedelta(days=i)
        rows.append({
            "fixture_id": f"{prefix}-{i}",
            "kickoff_at_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "settled_at_utc": (kickoff + timedelta(hours=3)).isoformat().replace("+00:00", "Z"),
            "target": 3 if i % 2 else 2,
            "source_reference": f"results-{prefix}-{i}",
        })
    metadata = {
        "dataset_id": prefix, "dataset_role": role, "source_name": "provider",
        "source_reference": "export", "access_basis": "contract",
        "label_schema": "full_time_goals_v1",
        "window_start_utc": start.isoformat().replace("+00:00", "Z"),
        "window_end_utc": end.isoformat().replace("+00:00", "Z"),
        "settlement_cutoff_utc": cutoff.isoformat().replace("+00:00", "Z"),
        "created_at_utc": created.isoformat().replace("+00:00", "Z"),
    }
    return build_dataset_manifest(metadata, rows)


def fixtures():
    start = datetime(2025, 1, 1, tzinfo=timezone.utc)
    train = make_manifest("train", "train", 3, start, start + timedelta(days=3),
                          start + timedelta(days=4), start + timedelta(days=5))
    hold_start = datetime(2025, 2, 1, tzinfo=timezone.utc)
    holdout = make_manifest("holdout", "hold", 3, hold_start, hold_start + timedelta(days=3),
                            hold_start + timedelta(days=4), hold_start + timedelta(days=5))
    catalogue = ["team_form", "league_rate"]
    train_rows = []
    for row in train["rows"]:
        for feature in catalogue:
            train_rows.append({
                "fixture_id": row["fixture_id"], "feature_name": feature, "value": 0.5,
                "source_reference": "historical-source",
                "source_available_at_utc": "2024-12-31T00:00:00Z",
                "observed_at_utc": "2025-01-01T00:00:00Z",
            })
    forecast_rows = []
    for row in holdout["rows"]:
        for feature in catalogue:
            forecast_rows.append({
                "fixture_id": row["fixture_id"], "feature_name": feature, "value": 0.6,
                "source_reference": "forecast-source",
                "source_available_at_utc": "2025-01-31T00:00:00Z",
                "observed_at_utc": "2025-01-31T01:00:00Z",
                "forecast_generated_at_utc": "2025-01-31T02:00:00Z",
            })
    return train, holdout, train_rows, forecast_rows, catalogue


def run(train, holdout, train_rows, forecast_rows, catalogue):
    return audit_point_in_time_features(
        train, holdout, train_rows, forecast_rows,
        training_cutoff_utc="2025-01-10T00:00:00Z",
        feature_catalogue=catalogue,
    )


def test_audit_accepts_point_in_time_snapshots_and_is_deterministic():
    args = fixtures()
    report = run(*args)
    assert report == run(*args)
    assert report["training_feature_snapshot_count"] == 6
    assert report["forecast_feature_snapshot_count"] == 6
    assert report["all_forecasts_generated_before_kickoff"] is True
    assert report["champion_selection_authorized"] is False


def test_rejects_training_feature_observed_after_cutoff():
    args = list(fixtures())
    args[2][0]["observed_at_utc"] = "2025-01-11T00:00:00Z"
    with pytest.raises(ValueError, match="after training cutoff"):
        run(*args)


def test_rejects_feature_not_yet_available_at_forecast_generation():
    args = list(fixtures())
    args[3][0]["source_available_at_utc"] = "2025-02-01T03:00:00Z"
    with pytest.raises(ValueError, match="unavailable at forecast generation"):
        run(*args)


def test_rejects_feature_observed_after_forecast_generation():
    args = list(fixtures())
    args[3][0]["observed_at_utc"] = "2025-01-31T03:00:00Z"
    with pytest.raises(ValueError, match="observed after forecast generation"):
        run(*args)


def test_rejects_forecast_generated_after_kickoff():
    args = list(fixtures())
    args[3][0]["forecast_generated_at_utc"] = "2025-02-01T12:00:00Z"
    with pytest.raises(ValueError, match="before kickoff"):
        run(*args)


def test_rejects_missing_feature_snapshot():
    args = list(fixtures())
    args[2].pop()
    with pytest.raises(ValueError, match="coverage is incomplete"):
        run(*args)


def test_rejects_duplicate_feature_snapshot():
    args = list(fixtures())
    args[2].append(dict(args[2][0]))
    with pytest.raises(ValueError, match="duplicate"):
        run(*args)


def test_rejects_training_holdout_fixture_overlap():
    args = list(fixtures())
    train = args[0]
    holdout = args[1]
    rows = [dict(row) for row in holdout["rows"]]
    rows[0]["fixture_id"] = train["rows"][0]["fixture_id"]
    metadata = dict(holdout["metadata"])
    args[1] = build_dataset_manifest(metadata, rows)
    with pytest.raises(ValueError, match="identifiers overlap"):
        run(*args)


def test_rejects_training_cutoff_at_or_after_holdout():
    args = list(fixtures())
    with pytest.raises(ValueError, match="precede holdout"):
        audit_point_in_time_features(
            args[0], args[1], args[2], args[3],
            training_cutoff_utc="2025-02-01T00:00:00Z",
            feature_catalogue=args[4],
        )


def test_rejects_unknown_feature_or_fixture_pair():
    args = list(fixtures())
    args[3][0]["feature_name"] = "undeclared_feature"
    with pytest.raises(ValueError, match="unexpected feature snapshot"):
        run(*args)

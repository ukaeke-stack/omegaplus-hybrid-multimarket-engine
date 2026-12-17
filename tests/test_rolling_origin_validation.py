from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.learning.dataset_provenance import build_dataset_manifest
from omegaplus_engine.learning.rolling_origin_validation import evaluate_rolling_origin_over25


def make_manifest(count=120):
    rows = []
    start = datetime(2025, 1, 1, 12, tzinfo=timezone.utc)
    for i in range(count):
        kickoff = start + timedelta(days=i)
        rows.append({
            "fixture_id": f"rolling-{i:04d}",
            "kickoff_at_utc": kickoff.isoformat().replace("+00:00", "Z"),
            "settled_at_utc": (kickoff + timedelta(hours=3)).isoformat().replace("+00:00", "Z"),
            "target": 3 if i % 2 else 2,
            "source_reference": f"source-{i}",
        })
    metadata = {
        "dataset_id": "rolling-holdout", "dataset_role": "holdout",
        "source_name": "provider", "source_reference": "export",
        "access_basis": "contract", "label_schema": "full_time_goals_v1",
        "window_start_utc": "2025-01-01T00:00:00Z",
        "window_end_utc": "2025-05-01T00:00:00Z",
        "settlement_cutoff_utc": "2025-05-02T00:00:00Z",
        "created_at_utc": "2025-05-03T00:00:00Z",
    }
    return build_dataset_manifest(metadata, rows)


def windows():
    return [
        {"window_id": f"period-{i}", "start_utc": f"2025-{month:02d}-01T00:00:00Z",
         "end_utc": f"2025-{next_month:02d}-01T00:00:00Z"}
        for i, (month, next_month) in enumerate(((1, 2), (2, 3), (3, 4), (4, 5)))
    ]


def predictions(manifest, late=False):
    result = []
    for row in manifest["rows"]:
        positive = row["target"] > 2
        generated = datetime.fromisoformat(row["kickoff_at_utc"].replace("Z", "+00:00")) - timedelta(hours=2)
        if late:
            generated = generated + timedelta(hours=3)
        result.append({
            "fixture_id": row["fixture_id"],
            "baseline_probability": 0.5,
            "candidate_probability": 0.8 if positive else 0.2,
            "generated_at_utc": generated.isoformat().replace("+00:00", "Z"),
        })
    return result


def evaluate(m=None, p=None, w=None, **kwargs):
    m = m or make_manifest()
    return evaluate_rolling_origin_over25(
        m, predictions(m) if p is None else p, windows() if w is None else w,
        baseline_model_fingerprint="a" * 64,
        candidate_model_fingerprint="b" * 64,
        minimum_fixtures_per_window=20,
        minimum_windows=3,
        **kwargs,
    )


def test_rolling_origin_reports_each_period_and_positive_improvement():
    report = evaluate()
    assert report["window_count"] == 4
    assert report["fixture_count"] == 120
    assert report["all_windows_improved"] is True
    assert report["positive_improvement_window_rate"] == 1.0
    assert [item["fixture_count"] for item in report["windows"]] == [31, 28, 31, 30]
    assert report["production_authorized"] is False


def test_rolling_origin_is_deterministic():
    assert evaluate() == evaluate()


def test_rejects_forecast_generated_after_kickoff():
    m = make_manifest()
    with pytest.raises(ValueError, match="before kickoff"):
        evaluate(m, p=predictions(m, late=True))


def test_rejects_overlapping_windows():
    w = windows()
    w[1]["start_utc"] = "2025-01-20T00:00:00Z"
    with pytest.raises(ValueError, match="non-overlapping"):
        evaluate(w=w)


def test_rejects_window_below_minimum_sample():
    w = windows()
    w[0]["end_utc"] = "2025-01-10T00:00:00Z"
    with pytest.raises(ValueError, match="exactly one"):
        evaluate(w=w)


def test_rejects_missing_prediction():
    m = make_manifest()
    with pytest.raises(ValueError, match="exactly match"):
        evaluate(m, p=predictions(m)[:-1])


def test_rejects_duplicate_prediction():
    m = make_manifest()
    p = predictions(m)
    p.append(p[0])
    with pytest.raises(ValueError, match="duplicate"):
        evaluate(m, p=p)


def test_rejects_insufficient_number_of_windows():
    with pytest.raises(ValueError, match="insufficient"):
        evaluate(w=windows()[:2])


def test_rejects_non_integer_goal_labels():
    m = make_manifest()
    rows = [dict(row) for row in m["rows"]]
    rows[0]["target"] = 2.5
    bad = build_dataset_manifest(m["metadata"], rows)
    with pytest.raises(ValueError, match="integer goals"):
        evaluate(bad)

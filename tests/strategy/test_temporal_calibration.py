from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.strategy.evaluation import EvaluationFold
from omegaplus_engine.strategy.temporal_calibration import bind_temporal_calibration


def dt(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def fixture(match_id, kickoff, goals):
    return MatchRecord(
        match_id=match_id, kickoff_utc=dt(kickoff), competition="Test League",
        home_team="Home", away_team="Away", home_goals=goals[0], away_goals=goals[1],
        source="test-source", retrieved_at_utc=dt("2025-02-02T12:00:00Z"),
    )


def setup_case():
    fold = EvaluationFold(
        "fold-1", dt("2025-01-01T00:00:00Z"),
        dt("2025-01-10T00:00:00Z"), dt("2025-02-01T00:00:00Z"),
    )
    records = []
    forecasts = []
    for index in range(120):
        kickoff = f"2025-01-{10 + (index % 20):02d}T12:00:00Z"
        target = index % 2
        match_id = f"match-{index:03d}"
        records.append(fixture(match_id, kickoff, (2, 1) if target else (1, 0)))
        forecasts.append({
            "match_id": match_id, "fold_id": "fold-1",
            "outcome": target, "competition": "Test League",
            "candidate": 0.8 if target else 0.2,
            "league_prevalence": 0.5,
        })
    evaluation = {
        "market_id": "over_2_5", "candidate_id": "candidate-test",
        "promotion_eligible": False, "evidence_fingerprint": "sha256:test",
        "folds": [{"fold_id": "fold-1"}],
        "forecast_rows": forecasts,
        "evaluation_fixture_ids": [row["match_id"] for row in forecasts],
        "training_fixture_ids": [],
    }
    return evaluation, records, (fold,)


def test_binds_temporal_rows_and_returns_calibration_report():
    evaluation, records, folds = setup_case()
    report = bind_temporal_calibration(evaluation, records, folds)
    assert report["forecast_count"] == 120
    assert report["overall_calibration"]["sample_size"] == 120
    assert report["canonical_fixture_timestamps_checked"] is True
    assert report["forecasting_authorized"] is False
    assert report["production_authorized"] is False


def test_rejects_fixture_assigned_to_wrong_temporal_fold():
    evaluation, records, folds = setup_case()
    evaluation["forecast_rows"][0]["fold_id"] = "unknown-fold"
    with pytest.raises(ValueError, match="unknown fold"):
        bind_temporal_calibration(evaluation, records, folds)


def test_rejects_kickoff_outside_declared_fold():
    evaluation, records, folds = setup_case()
    records[0] = fixture("match-000", "2025-02-02T12:00:00Z", (2, 1))
    with pytest.raises(ValueError, match="outside its assigned fold"):
        bind_temporal_calibration(evaluation, records, folds)


def test_rejects_mismatched_settled_outcome():
    evaluation, records, folds = setup_case()
    evaluation["forecast_rows"][0]["outcome"] = 1 - evaluation["forecast_rows"][0]["outcome"]
    with pytest.raises(ValueError, match="does not match"):
        bind_temporal_calibration(evaluation, records, folds)


def test_rejects_incomplete_evaluation_fixture_manifest():
    evaluation, records, folds = setup_case()
    evaluation["evaluation_fixture_ids"].pop()
    with pytest.raises(ValueError, match="do not exactly match"):
        bind_temporal_calibration(evaluation, records, folds)


def test_per_fold_small_samples_are_reported_not_fabricated():
    evaluation, records, folds = setup_case()
    report = bind_temporal_calibration(
        evaluation, records, folds, minimum_calibration_samples=150,
    )
    assert report["overall_calibration"] is None
    assert report["overall_calibration_status"] == "insufficient_sample_for_standalone_calibration"
    assert report["folds"]["fold-1"]["calibration_report"] is None
    assert report["folds"]["fold-1"]["status"] == "insufficient_sample_for_standalone_calibration"

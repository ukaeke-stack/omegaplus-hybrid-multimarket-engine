from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.forecast_registry import ForecastRegistry

NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
BUNDLE = {
    "fixture": {"fixture_id": "fx-1"},
    "generated_at_utc": NOW.isoformat(),
    "production_approved": False,
    "model_metadata": {"model": "hybrid", "training_rows": 250},
    "forecasts": {
        "over_2_5": {
            "outcomes": ["over", "under"],
            "raw_probabilities": {"over": 0.6, "under": 0.4},
            "probabilities": {"over": 0.65, "under": 0.35},
            "calibration_applied": True,
            "readiness_status": "shadow_candidate",
            "production_eligible": False,
        }
    },
}


def test_registers_and_reopens_immutable_forecast(tmp_path):
    path = tmp_path / "registry.sqlite"
    registry = ForecastRegistry(path)
    ids = registry.register_bundle(BUNDLE, model_version="hybrid-v1", kickoff_utc=NOW + timedelta(hours=2))
    assert ids == registry.register_bundle(BUNDLE, model_version="hybrid-v1", kickoff_utc=NOW + timedelta(hours=2))
    reopened = ForecastRegistry(path).get_forecast(ids[0])
    assert reopened["raw_probabilities"] == BUNDLE["forecasts"]["over_2_5"]["raw_probabilities"]
    assert reopened["probabilities"] == BUNDLE["forecasts"]["over_2_5"]["probabilities"]
    assert reopened["current_state"] == "generated"


def test_keeps_market_forecasts_separate(tmp_path):
    bundle = {**BUNDLE, "forecasts": {
        **BUNDLE["forecasts"],
        "match_result_1x2": {
            "outcomes": ["home", "draw", "away"],
            "raw_probabilities": {"home": .5, "draw": .25, "away": .25},
            "probabilities": {"home": .5, "draw": .25, "away": .25},
            "calibration_applied": False, "readiness_status": "shadow_candidate",
            "production_eligible": False,
        },
    }}
    registry = ForecastRegistry(tmp_path / "db.sqlite")
    ids = registry.register_bundle(
        bundle, model_version="v1", kickoff_utc=NOW + timedelta(hours=1)
    )
    assert len(ids) == 2
    assert len(set(ids)) == 2

    records = [registry.get_forecast(forecast_id) for forecast_id in ids]
    by_market = {record["market_id"]: record for record in records}
    assert set(by_market) == {"over_2_5", "match_result_1x2"}
    assert by_market["over_2_5"]["outcomes"] == ["over", "under"]
    assert by_market["match_result_1x2"]["outcomes"] == ["home", "draw", "away"]
    assert by_market["over_2_5"]["probabilities"] == {"over": .65, "under": .35}
    assert by_market["match_result_1x2"]["probabilities"] == {
        "home": .5, "draw": .25, "away": .25
    }


def test_rejects_forecast_after_kickoff(tmp_path):
    with pytest.raises(ValueError, match="must precede"):
        ForecastRegistry(tmp_path / "db.sqlite").register_bundle(
            BUNDLE, model_version="v1", kickoff_utc=NOW)


def test_rejects_production_bundle(tmp_path):
    with pytest.raises(ValueError, match="production-approved"):
        ForecastRegistry(tmp_path / "db.sqlite").register_bundle(
            {**BUNDLE, "production_approved": True}, model_version="v1",
            kickoff_utc=NOW + timedelta(hours=1))


def test_lifecycle_is_append_only_and_terminal(tmp_path):
    registry = ForecastRegistry(tmp_path / "db.sqlite")
    forecast_id = registry.register_bundle(
        BUNDLE, model_version="v1", kickoff_utc=NOW + timedelta(hours=1))[0]
    shadow_at = NOW + timedelta(hours=1)
    registry.append_event(forecast_id, "shadowed", occurred_at_utc=shadow_at)
    with pytest.raises(ValueError, match="must be created through settle_forecast"):
        registry.append_event(
            forecast_id, "settled", occurred_at_utc=shadow_at + timedelta(hours=2),
            payload={"result_version_id": "result-v1", "outcome": "home"},
        )
    record = registry.get_forecast(forecast_id)
    assert record["current_state"] == "shadowed"
    assert len(record["events"]) == 1
    registry.append_event(
        forecast_id, "voided", occurred_at_utc=shadow_at + timedelta(hours=3)
    )
    assert registry.get_forecast(forecast_id)["current_state"] == "voided"
    with pytest.raises(ValueError, match="invalid lifecycle"):
        registry.append_event(
            forecast_id, "shadowed", occurred_at_utc=shadow_at + timedelta(hours=4)
        )


def test_rejects_missing_settlement_evidence(tmp_path):
    registry = ForecastRegistry(tmp_path / "db.sqlite")
    forecast_id = registry.register_bundle(
        BUNDLE, model_version="v1", kickoff_utc=NOW + timedelta(hours=1))[0]
    with pytest.raises(ValueError, match="must be created through settle_forecast"):
        registry.append_event(forecast_id, "settled", occurred_at_utc=NOW + timedelta(hours=1))


def test_rejects_probability_distribution_mismatch(tmp_path):
    bad = {**BUNDLE, "forecasts": {"over_2_5": {
        **BUNDLE["forecasts"]["over_2_5"], "probabilities": {"over": .8, "under": .8}
    }}}
    with pytest.raises(ValueError, match="must sum to one"):
        ForecastRegistry(tmp_path / "db.sqlite").register_bundle(
            bad, model_version="v1", kickoff_utc=NOW + timedelta(hours=1))

def test_rejects_catalogue_outcome_mismatch(tmp_path):
    bad = {**BUNDLE, "forecasts": {"over_2_5": {
        **BUNDLE["forecasts"]["over_2_5"], "outcomes": ["home", "away"],
        "raw_probabilities": {"home": .5, "away": .5},
        "probabilities": {"home": .5, "away": .5},
    }}}
    with pytest.raises(ValueError, match="ordered market catalogue"):
        ForecastRegistry(tmp_path / "db.sqlite").register_bundle(
            bad, model_version="v1", kickoff_utc=NOW + timedelta(hours=1))


def test_rejects_planned_catalogue_market(tmp_path):
    planned = {**BUNDLE, "forecasts": {"half_time_result": {
        "outcomes": ["home", "draw", "away"],
        "raw_probabilities": {"home": .5, "draw": .25, "away": .25},
        "probabilities": {"home": .5, "draw": .25, "away": .25},
        "calibration_applied": False, "readiness_status": "shadow_candidate",
        "production_eligible": False,
    }}}
    with pytest.raises(ValueError, match="not enabled"):
        ForecastRegistry(tmp_path / "db.sqlite").register_bundle(
            planned, model_version="v1", kickoff_utc=NOW + timedelta(hours=1))


def test_in_memory_registry_survives_operation_connections():
    registry = ForecastRegistry(":memory:")
    ids = registry.register_bundle(
        BUNDLE, model_version="memory-v1", kickoff_utc=NOW + timedelta(hours=1)
    )
    assert registry.get_forecast(ids[0])["fixture_id"] == "fx-1"
    assert registry.register_bundle(
        BUNDLE, model_version="memory-v1", kickoff_utc=NOW + timedelta(hours=1)
    ) == ids
    assert registry.get_forecast(ids[0])["current_state"] == "generated"

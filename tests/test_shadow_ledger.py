from datetime import datetime, timedelta, timezone
import pytest

from omegaplus_engine.validation.shadow_ledger import Over25ShadowLedger

UTC = timezone.utc
MODEL = "a" * 64
DATASET = "b" * 64


def ledger():
    return Over25ShadowLedger()


def test_forecast_must_be_created_before_kickoff_and_is_immutable():
    db = ledger()
    kickoff = datetime(2025, 5, 1, 18, tzinfo=UTC)
    with pytest.raises(ValueError, match="before kickoff"):
        db.record_forecast(
            fixture_id="fixture-1", competition_id="league-1",
            kickoff_utc=kickoff, issued_at_utc=kickoff,
            over25_probability=0.62, model_sha256=MODEL, dataset_sha256=DATASET,
        )
    forecast = db.record_forecast(
        fixture_id="fixture-1", competition_id="league-1",
        kickoff_utc=kickoff, issued_at_utc=kickoff - timedelta(hours=4),
        over25_probability=0.62, model_sha256=MODEL, dataset_sha256=DATASET,
    )
    with pytest.raises(ValueError, match="already has a shadow forecast"):
        db.record_forecast(
            fixture_id="fixture-1", competition_id="league-1",
            kickoff_utc=kickoff, issued_at_utc=kickoff - timedelta(hours=2),
            over25_probability=0.70, model_sha256=MODEL, dataset_sha256=DATASET,
        )
    assert forecast.startswith("shadow_")
    db.close()


def test_settlement_requires_after_kickoff_and_cannot_be_replaced():
    db = ledger()
    kickoff = datetime(2025, 5, 1, 18, tzinfo=UTC)
    forecast = db.record_forecast(
        fixture_id="fixture-2", competition_id="league-1",
        kickoff_utc=kickoff, issued_at_utc=kickoff - timedelta(hours=4),
        over25_probability=0.7, model_sha256=MODEL, dataset_sha256=DATASET,
    )
    with pytest.raises(ValueError, match="after fixture kickoff"):
        db.settle(forecast, settled_at_utc=kickoff, over25_result=1,
                  result_source_url="https://example.com/result", publisher="Example")
    settlement = db.settle(
        forecast, settled_at_utc=kickoff + timedelta(hours=3), over25_result=1,
        result_source_url="https://example.com/result", publisher="Example",
    )
    with pytest.raises(ValueError, match="already settled"):
        db.settle(
            forecast, settled_at_utc=kickoff + timedelta(hours=4), over25_result=0,
            result_source_url="https://example.com/other", publisher="Other",
        )
    assert settlement.startswith("settlement_")
    db.close()


def test_summary_reports_only_settled_observations_and_pending_count():
    db = ledger()
    kickoff = datetime(2025, 5, 1, 18, tzinfo=UTC)
    first = db.record_forecast(
        fixture_id="fixture-3", competition_id="league-1",
        kickoff_utc=kickoff, issued_at_utc=kickoff - timedelta(hours=4),
        over25_probability=0.8, model_sha256=MODEL, dataset_sha256=DATASET,
    )
    db.record_forecast(
        fixture_id="fixture-4", competition_id="league-1",
        kickoff_utc=kickoff + timedelta(days=1), issued_at_utc=kickoff,
        over25_probability=0.3, model_sha256=MODEL, dataset_sha256=DATASET,
    )
    db.settle(first, settled_at_utc=kickoff + timedelta(hours=3), over25_result=1,
              result_source_url="https://example.com/result", publisher="Example")
    summary = db.summary()
    assert summary["settled_fixtures"] == 1
    assert summary["pending_fixtures"] == 1
    assert summary["brier_score"] == pytest.approx(0.04)
    assert summary["status"] == "descriptive_shadow_results_not_promotion_evidence"
    db.close()

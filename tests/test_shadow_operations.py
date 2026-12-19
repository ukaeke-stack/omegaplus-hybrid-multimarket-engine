from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.source_registry import DataSource
from omegaplus_engine.validation.shadow_ledger import Over25ShadowLedger
from omegaplus_engine.validation.shadow_operations import (
    ShadowOperationsJournal, classify_provider_error, evaluate_shadow_health,
    issue_shadow_forecast, retry_delay_seconds,
)

UTC = timezone.utc
NOW = datetime(2026, 12, 18, 10, 0, tzinfo=UTC)
MODEL = "a" * 64
DATASET = "b" * 64


class HttpError(Exception):
    def __init__(self, status_code):
        self.status_code = status_code


def source(**overrides):
    values = dict(source_id="approved-feed", provider_name="Approved Feed",
                  source_type="licensed_feed", enabled=True)
    values.update(overrides)
    return DataSource(**values)


def invoke(ledger, journal, **overrides):
    args = dict(run_id="run-001", source=source(), fixture_id="fixture-1",
                competition_id="league-1", kickoff_utc=NOW + timedelta(hours=2),
                issued_at_utc=NOW, data_observed_at_utc=NOW - timedelta(minutes=5),
                maximum_data_age=timedelta(minutes=30), over25_probability=0.62,
                model_sha256=MODEL, dataset_sha256=DATASET, model_lifecycle="research_only",
                model_artifact_verified=True, dataset_snapshot_verified=True)
    args.update(overrides)
    return issue_shadow_forecast(ledger, journal, **args)


def test_forecast_requires_acquisition_permission_and_records_block():
    ledger, journal = Over25ShadowLedger(), ShadowOperationsJournal()
    with pytest.raises(PermissionError):
        invoke(ledger, journal, source=source(enabled=False))
    assert journal.counts()["blocked"] == 1


def test_forecast_rejects_unverified_artifact_and_stale_data():
    ledger, journal = Over25ShadowLedger(), ShadowOperationsJournal()
    with pytest.raises(ValueError):
        invoke(ledger, journal, model_artifact_verified=False)
    with pytest.raises(ValueError, match="stale_data"):
        invoke(ledger, journal, run_id="run-002",
               data_observed_at_utc=NOW - timedelta(hours=2))
    assert journal.counts()["blocked"] == 2


def test_forecast_is_recorded_once_and_duplicate_is_not_retried():
    ledger, journal = Over25ShadowLedger(), ShadowOperationsJournal()
    first = invoke(ledger, journal)
    with pytest.raises(ValueError, match="already has"):
        invoke(ledger, journal, run_id="run-002")
    assert first
    assert journal.counts()["success"] == 1
    assert journal.counts()["blocked"] == 1


def test_error_classification_and_bounded_backoff():
    assert classify_provider_error(TimeoutError())[1] is True
    assert classify_provider_error(HttpError(429)) == ("rate_limited", True)
    assert classify_provider_error(HttpError(403)) == ("permission_denied", False)
    assert retry_delay_seconds(1) == 2
    assert retry_delay_seconds(8, cap_seconds=30) == 30


def test_health_alerts_respect_minimum_sample_and_drift_thresholds():
    alerts = evaluate_shadow_health(
        now_utc=NOW, last_success_at_utc=NOW - timedelta(hours=2),
        pending_results=3, oldest_pending_since_utc=NOW - timedelta(days=2),
        maximum_success_gap=timedelta(hours=1), maximum_settlement_lag=timedelta(hours=12),
        settled_sample_count=250, minimum_scoring_sample=100,
        brier_score=0.28, brier_alert_threshold=0.22,
    )
    codes = {item["code"] for item in alerts}
    assert {"shadow_run_stale", "results_pending_too_long", "brier_score_drift"} <= codes
    assert "insufficient_scoring_sample" not in codes


def test_health_does_not_flag_metrics_below_minimum_sample():
    alerts = evaluate_shadow_health(
        now_utc=NOW, last_success_at_utc=NOW, pending_results=0,
        oldest_pending_since_utc=None, maximum_success_gap=timedelta(hours=1),
        maximum_settlement_lag=timedelta(hours=1), settled_sample_count=2,
        minimum_scoring_sample=100, brier_score=0.9, brier_alert_threshold=0.1,
    )
    assert {item["code"] for item in alerts} == {"insufficient_scoring_sample"}

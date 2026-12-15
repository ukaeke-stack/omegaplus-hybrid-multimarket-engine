import copy

import pytest

from omegaplus_engine.labels.training_source_reliability_drift import (
    monitor_training_source_reliability_history,
)


def _report(day, fingerprint, agreement, coverage=0.95, samples=100, source="provider-a"):
    return {
        "source_reliability_evaluation_schema": "omegaplus-training-source-reliability-v1",
        "source_reliability_report_fingerprint": fingerprint,
        "as_of_utc": f"2026-12-{day:02d}T12:00:00Z",
        "sources": {
            source: {
                "paired_sample_count": samples,
                "agreement_rate": agreement,
                "reference_coverage_rate": coverage,
            }
        },
    }


def _history():
    return [
        _report(1, "report-1", 0.98),
        _report(5, "report-2", 0.97, coverage=0.94),
        _report(10, "report-3", 0.80, coverage=0.70),
    ]


def _policy():
    return {
        "minimum_historical_periods": 2,
        "minimum_paired_samples_per_period": 50,
        "maximum_agreement_rate_drop": 0.05,
        "maximum_coverage_rate_drop": 0.10,
        "minimum_latest_agreement_rate": 0.90,
        "minimum_latest_coverage_rate": 0.80,
    }


def test_deteriorating_source_generates_agreement_and_coverage_alerts():
    report = monitor_training_source_reliability_history(_history(), policy=_policy())
    source = report["sources"]["provider-a"]
    assert report["passed"] is False
    assert source["agreement_rate_drop"] == pytest.approx(0.175)
    assert source["coverage_rate_drop"] == pytest.approx(0.245)
    assert "agreement_deterioration_exceeds_policy" in source["issues"]
    assert "coverage_deterioration_exceeds_policy" in source["issues"]


def test_stable_source_passes():
    history = [
        _report(1, "stable-1", 0.96, coverage=0.95),
        _report(5, "stable-2", 0.97, coverage=0.96),
        _report(10, "stable-3", 0.95, coverage=0.94),
    ]
    report = monitor_training_source_reliability_history(history, policy=_policy())
    assert report["passed"] is True
    assert report["alert_count"] == 0


def test_insufficient_samples_are_not_used_in_baseline():
    history = _history()
    history[1]["sources"]["provider-a"]["paired_sample_count"] = 10
    report = monitor_training_source_reliability_history(history, policy=_policy())
    source = report["sources"]["provider-a"]
    assert source["qualified_historical_period_count"] == 1
    assert "insufficient_qualified_historical_periods" in source["issues"]


def test_missing_latest_provider_report_generates_alert():
    history = _history()
    history[-1]["sources"] = {}
    report = monitor_training_source_reliability_history(history, policy=_policy())
    assert "latest_period_missing" in report["sources"]["provider-a"]["issues"]


def test_duplicate_or_nonchronological_reports_are_rejected():
    history = _history()
    history[1]["source_reliability_report_fingerprint"] = "report-1"
    with pytest.raises(ValueError, match="duplicate report fingerprint"):
        monitor_training_source_reliability_history(history, policy=_policy())
    history = _history()
    history[2]["as_of_utc"] = history[1]["as_of_utc"]
    with pytest.raises(ValueError, match="strictly chronological"):
        monitor_training_source_reliability_history(history, policy=_policy())


def test_invalid_policy_and_rates_are_rejected():
    policy = _policy()
    policy["maximum_agreement_rate_drop"] = 1.5
    with pytest.raises(ValueError, match="between zero and one"):
        monitor_training_source_reliability_history(_history(), policy=policy)
    history = _history()
    history[-1]["sources"]["provider-a"]["agreement_rate"] = float("nan")
    with pytest.raises(ValueError, match="finite rate"):
        monitor_training_source_reliability_history(history, policy=_policy())


def test_deterministic_and_does_not_mutate_history():
    history = _history()
    before = copy.deepcopy(history)
    first = monitor_training_source_reliability_history(history, policy=_policy())
    second = monitor_training_source_reliability_history(history, policy=_policy())
    assert first["history_monitor_fingerprint"] == second["history_monitor_fingerprint"]
    assert history == before
    assert first["history_persisted"] is False

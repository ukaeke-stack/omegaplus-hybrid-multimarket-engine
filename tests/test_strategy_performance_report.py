from datetime import datetime, timedelta, timezone

from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.performance_report import ShadowPerformanceReportService
from omegaplus_engine.strategy.shadow import ShadowForecastLedger

UTC = timezone.utc
NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
RESEARCH_FP = "sha256:" + "a" * 64


def candidate(half_life=90):
    return StrategyCandidate(
        market_id="over_2_5",
        strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:performance-report-test",
        hypothesis=f"Performance report test candidate {half_life}.",
    )


def add_forecast(ledger, item, benchmark, index, probability):
    kickoff = NOW + timedelta(days=index + 1)
    ledger.record_paired_forecast(
        item, benchmark,
        match_id=f"fixture-{index}",
        competition="League A",
        home_team=f"Home {index}",
        away_team=f"Away {index}",
        kickoff_utc=kickoff,
        forecast_at_utc=kickoff - timedelta(hours=2),
        candidate_frozen_at_utc=NOW,
        research_dataset_fingerprint=RESEARCH_FP,
        candidate_probability=probability,
        benchmark_probability=0.6,
    )


def settle(ledger, item, index, outcome):
    settled_at = NOW + timedelta(days=index + 1, hours=4)
    ledger.settle_fixture(
        item.market_id, item.candidate_id, f"fixture-{index}",
        outcome=outcome,
        source_provenance="verified-evidence:test",
        settled_at_utc=settled_at,
        retrieved_at_utc=settled_at + timedelta(minutes=5),
    )


def test_report_is_windowed_reproducible_and_sample_gated():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    for index, probability in enumerate((0.8, 0.3, 0.65, 0.9)):
        add_forecast(ledger, item, benchmark, index, probability)
    settle(ledger, item, 0, True)
    settle(ledger, item, 1, False)
    settle(ledger, item, 3, True)

    service = ShadowPerformanceReportService(ledger)
    start, end = NOW + timedelta(days=1), NOW + timedelta(days=4)
    insufficient = service.build(
        item.market_id, item.candidate_id,
        window_start_utc=start, window_end_utc=end, minimum_samples=3,
        page_size=1,
    )
    assert insufficient["status"] == "insufficient_sample"
    assert insufficient["forecast_count"] == 3
    assert insufficient["settled_count"] == 2
    assert insufficient["pending_count"] == 1
    assert insufficient["coverage"] == 2 / 3
    assert insufficient["candidate_metrics"] is None
    assert insufficient["metric_deltas_candidate_minus_benchmark"] is None

    ready = service.build(
        item.market_id, item.candidate_id,
        window_start_utc=start, window_end_utc=end, minimum_samples=2,
        page_size=2,
    )
    repeated = service.build(
        item.market_id, item.candidate_id,
        window_start_utc=start, window_end_utc=end, minimum_samples=2,
        page_size=1,
    )
    assert ready["status"] == "ready"
    assert ready["settled_count"] == 2
    assert ready["candidate_metrics"]["brier_score"] >= 0
    assert ready["benchmark_metrics"]["log_loss"] >= 0
    assert ready["report_fingerprint"] == repeated["report_fingerprint"]
    assert ready["report_id"] == ready["report_fingerprint"]
    assert ready["candidate_artifact_fingerprint"] == item.artifact_fingerprint
    assert ready["benchmark_id"] == benchmark.candidate_id
    ledger.close()


def test_report_empty_window_does_not_invent_zero_metrics():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(), candidate(180)
    add_forecast(ledger, item, benchmark, 0, 0.7)
    service = ShadowPerformanceReportService(ledger)
    report = service.build(
        item.market_id, item.candidate_id,
        window_start_utc=NOW + timedelta(days=10),
        window_end_utc=NOW + timedelta(days=11),
        minimum_samples=1,
    )
    assert report["status"] == "insufficient_sample"
    assert report["forecast_count"] == 0
    assert report["settled_count"] == 0
    assert report["coverage"] is None
    assert report["candidate_metrics"] is None
    ledger.close()

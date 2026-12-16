from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.strategy.contracts import StrategyCandidate
from omegaplus_engine.strategy.shadow import ShadowForecastLedger
from omegaplus_engine.strategy.performance_drift import ShadowPerformanceDriftAnalyzer

UTC = timezone.utc
FROZEN = datetime(2026, 12, 1, 0, 0, tzinfo=UTC)
BASE_START = datetime(2026, 12, 2, 0, 0, tzinfo=UTC)
BASE_END = datetime(2026, 12, 6, 0, 0, tzinfo=UTC)
RECENT_START = datetime(2026, 12, 7, 0, 0, tzinfo=UTC)
RECENT_END = datetime(2026, 12, 11, 0, 0, tzinfo=UTC)


def candidate(half_life):
    return StrategyCandidate(
        market_id="over_2_5", strategy_family="poisson_decay",
        parameters={"half_life_days": half_life, "prior_strength": 8},
        code_version="git:drift-test", hypothesis=f"Drift test {half_life}.",
    )


def add_fixture(ledger, item, benchmark, index, kickoff, probability, outcome):
    match_id = f"drift-fixture-{index}"
    ledger.record_paired_forecast(
        item, benchmark, match_id=match_id, competition="Test League",
        home_team=f"Home {index}", away_team=f"Away {index}",
        kickoff_utc=kickoff, forecast_at_utc=kickoff - timedelta(hours=2),
        candidate_frozen_at_utc=FROZEN,
        research_dataset_fingerprint="sha256:" + "c" * 64,
        candidate_probability=probability, benchmark_probability=0.5,
    )
    settled = kickoff + timedelta(hours=3)
    ledger.settle_fixture(
        item.market_id, item.candidate_id, match_id,
        outcome=outcome, source_provenance="consensus:test",
        settled_at_utc=settled, retrieved_at_utc=settled + timedelta(minutes=5),
    )


def populated_ledger():
    ledger = ShadowForecastLedger()
    item, benchmark = candidate(90), candidate(180)
    baseline = [
        (0.55, 1), (0.60, 0), (0.65, 1), (0.70, 0),
    ]
    recent = [
        (0.90, 0), (0.92, 0), (0.88, 0), (0.95, 1),
    ]
    for i, (probability, outcome) in enumerate(baseline):
        add_fixture(ledger, item, benchmark, i,
                    BASE_START + timedelta(hours=12 * i), probability, outcome)
    for i, (probability, outcome) in enumerate(recent, start=4):
        add_fixture(ledger, item, benchmark, i,
                    RECENT_START + timedelta(hours=12 * (i - 4)), probability, outcome)
    return ledger, item


def test_reports_window_metrics_coverage_and_deterministic_drift_signals():
    ledger, item = populated_ledger()
    try:
        analyzer = ShadowPerformanceDriftAnalyzer(ledger)
        kwargs = dict(
            baseline_start_utc=BASE_START, baseline_end_utc=BASE_END,
            recent_start_utc=RECENT_START, recent_end_utc=RECENT_END,
            minimum_samples=4, bootstrap_replicates=200,
        )
        first = analyzer.analyze("over_2_5", item.candidate_id, **kwargs)
        second = analyzer.analyze("over_2_5", item.candidate_id, **kwargs)
        assert first["report_fingerprint"] == second["report_fingerprint"]
        assert first["baseline_window"]["settled_count"] == 4
        assert first["recent_window"]["settled_count"] == 4
        assert first["baseline_window"]["settlement_coverage"] == 1.0
        assert first["recent_window"]["settlement_coverage"] == 1.0
        assert first["changes_recent_minus_baseline"]["mean_predicted_probability"] > 0
        assert first["changes_recent_minus_baseline"]["brier_score"] > 0
        assert first["bootstrap_confidence_intervals_95"]["brier_score_delta"][0] <= first["bootstrap_confidence_intervals_95"]["brier_score_delta"][1]
        assert "probability_distribution_shift" in first["drift_signals"]
    finally:
        ledger.close()


def test_requires_non_overlapping_windows_and_minimum_samples():
    ledger, item = populated_ledger()
    try:
        analyzer = ShadowPerformanceDriftAnalyzer(ledger)
        with pytest.raises(ValueError, match="non-overlapping"):
            analyzer.analyze(
                "over_2_5", item.candidate_id,
                baseline_start_utc=BASE_START, baseline_end_utc=RECENT_START,
                recent_start_utc=BASE_END, recent_end_utc=RECENT_END,
                minimum_samples=2, bootstrap_replicates=100,
            )
        with pytest.raises(ValueError, match="requires at least"):
            analyzer.analyze(
                "over_2_5", item.candidate_id,
                baseline_start_utc=BASE_START, baseline_end_utc=BASE_END,
                recent_start_utc=RECENT_START, recent_end_utc=RECENT_END,
                minimum_samples=5, bootstrap_replicates=100,
            )
    finally:
        ledger.close()


def test_exposes_incomplete_settlement_coverage():
    ledger, item = populated_ledger()
    try:
        rows = ledger.list_settlements("over_2_5", item.candidate_id)
        # Remove one row only in this isolated test fixture by using a second
        # ledger that records the same forecast cohort with a missing result.
        partial = ShadowForecastLedger()
        benchmark = candidate(180)
        for i, probability in enumerate((0.55, 0.60, 0.65, 0.70)):
            kickoff = BASE_START + timedelta(hours=12 * i)
            partial.record_paired_forecast(
                item, benchmark, match_id=f"base-{i}", competition="Test League",
                home_team=f"Home {i}", away_team=f"Away {i}", kickoff_utc=kickoff,
                forecast_at_utc=kickoff - timedelta(hours=2),
                candidate_frozen_at_utc=FROZEN,
                research_dataset_fingerprint="sha256:" + "c" * 64,
                candidate_probability=probability, benchmark_probability=0.5,
            )
            if i < 3:
                settled = kickoff + timedelta(hours=3)
                partial.settle_fixture(
                    "over_2_5", item.candidate_id, f"base-{i}", outcome=bool(i % 2),
                    source_provenance="consensus:test", settled_at_utc=settled,
                    retrieved_at_utc=settled + timedelta(minutes=5),
                )
        for i, probability in enumerate((0.90, 0.92, 0.88, 0.95), start=4):
            kickoff = RECENT_START + timedelta(hours=12 * (i - 4))
            partial.record_paired_forecast(
                item, benchmark, match_id=f"recent-{i}", competition="Test League",
                home_team=f"Home {i}", away_team=f"Away {i}", kickoff_utc=kickoff,
                forecast_at_utc=kickoff - timedelta(hours=2),
                candidate_frozen_at_utc=FROZEN,
                research_dataset_fingerprint="sha256:" + "c" * 64,
                candidate_probability=probability, benchmark_probability=0.5,
            )
            settled = kickoff + timedelta(hours=3)
            partial.settle_fixture(
                "over_2_5", item.candidate_id, f"recent-{i}", outcome=bool(i % 2),
                source_provenance="consensus:test", settled_at_utc=settled,
                retrieved_at_utc=settled + timedelta(minutes=5),
            )
        report = ShadowPerformanceDriftAnalyzer(partial).analyze(
            "over_2_5", item.candidate_id,
            baseline_start_utc=BASE_START, baseline_end_utc=BASE_END,
            recent_start_utc=RECENT_START, recent_end_utc=RECENT_END,
            minimum_samples=3, bootstrap_replicates=100,
        )
        assert report["baseline_window"]["forecast_count"] == 4
        assert report["baseline_window"]["settled_count"] == 3
        assert report["baseline_window"]["settlement_coverage"] == 0.75
        partial.close()
    finally:
        ledger.close()

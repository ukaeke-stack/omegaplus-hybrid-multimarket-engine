from datetime import datetime, timezone

from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger
from omegaplus_engine.reporting.performance_snapshot import PerformanceSnapshotService


def test_snapshot_reports_daily_cumulative_and_pending_separately():
    ledger = PredictionPerformanceLedger()
    ledger.publish_report(
        report_id="r-1",
        report_date_wat="2026-12-15",
        report_type="omegaplus_over25",
        published_at_utc=datetime(2026, 12, 15, 8, 0, tzinfo=timezone.utc),
        selections=[
            {
                "selection_id": "s-1", "match_id": "m-1", "competition": "League",
                "home_team": "A", "away_team": "B",
                "kickoff_utc": datetime(2026, 12, 15, 15, 0, tzinfo=timezone.utc),
                "market": "over_2_5", "selection": "Over 2.5 goals",
                "confidence_pct": 70, "source_refs": ["fixture-source"],
            },
            {
                "selection_id": "s-2", "match_id": "m-2", "competition": "League",
                "home_team": "C", "away_team": "D",
                "kickoff_utc": datetime(2026, 12, 15, 16, 0, tzinfo=timezone.utc),
                "market": "over_2_5", "selection": "Over 2.5 goals",
                "confidence_pct": 65, "source_refs": ["fixture-source"],
            },
        ],
    )
    ledger.append_settlement(
        "s-1", status="win", home_goals=2, away_goals=1,
        source_provenance="two-source-consensus",
        settled_at_utc=datetime(2026, 12, 15, 19, 0, tzinfo=timezone.utc),
        retrieved_at_utc=datetime(2026, 12, 15, 19, 1, tzinfo=timezone.utc),
    )

    snapshot = PerformanceSnapshotService(ledger).for_report("r-1")

    assert snapshot["timezone"] == "Africa/Lagos"
    assert snapshot["daily"]["published"] == 2
    assert snapshot["daily"]["win"] == 1
    assert snapshot["daily"]["pending"] == 1
    assert snapshot["daily"]["accuracy_pct"] == 100.0
    assert snapshot["cumulative"]["accuracy_pct"] == 100.0
    assert snapshot["report_history"]["report_id"] == "r-1"


def test_snapshot_empty_decisions_returns_null_accuracy():
    ledger = PredictionPerformanceLedger()
    ledger.publish_report(
        report_id="r-empty", report_date_wat="2026-12-16",
        report_type="daily_deep_picks",
        published_at_utc=datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc),
        selections=[{
            "selection_id": "s-pending", "match_id": "m-pending",
            "competition": "League", "home_team": "A", "away_team": "B",
            "kickoff_utc": datetime(2026, 12, 16, 15, 0, tzinfo=timezone.utc),
            "market": "over_2_5", "selection": "Over 2.5 goals",
            "confidence_pct": 50, "source_refs": ["fixture-source"],
        }],
    )
    snapshot = PerformanceSnapshotService(ledger).for_date("2026-12-16")
    assert snapshot["daily"]["accuracy_pct"] is None
    assert snapshot["daily"]["pending"] == 1

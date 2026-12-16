from datetime import datetime, timezone

import pytest

from omegaplus_engine.reporting.daily_publisher import DailyReportPublisher
from omegaplus_engine.reporting.performance_ledger import PredictionPerformanceLedger


PUBLISHED = datetime(2026, 12, 16, 8, 0, tzinfo=timezone.utc)


def selection(**overrides):
    row = {
        "match_id": "match-001",
        "competition": "Premier Division",
        "home_team": "Alpha FC",
        "away_team": "Beta FC",
        "kickoff_utc": datetime(2026, 12, 16, 16, 0, tzinfo=timezone.utc),
        "market": "over_2_5",
        "selection": "Over 2.5 goals",
        "confidence_pct": 73.0,
        "source_refs": ["fixture-provider:match-001", "model-run:run-42"],
    }
    row.update(overrides)
    return row


def test_daily_publisher_persists_and_retries_identically():
    ledger = PredictionPerformanceLedger()
    publisher = DailyReportPublisher(ledger)
    args = {
        "report_date_wat": "2026-12-16",
        "report_type": "omegaplus_over25",
        "published_at_utc": PUBLISHED,
        "selections": [selection()],
        "source_manifest": {"fixture_provider": "provider-a", "model_run": "run-42"},
    }

    first = publisher.publish(**args)
    retry = publisher.publish(**args)

    assert first["status"] == "report_published"
    assert retry["status"] == "existing_report_reused"
    assert first["report_id"] == retry["report_id"]
    assert first["selection_count"] == 1
    history = ledger.report_history(first["report_id"])
    assert history["selections"][0]["market"] == "over_2_5"
    assert history["selections"][0]["selection"] == "Over 2.5 goals"
    assert history["selections"][0]["source_refs"] == [
        "fixture-provider:match-001", "model-run:run-42"
    ]


def test_omegaplus_report_rejects_non_over25_markets():
    publisher = DailyReportPublisher(PredictionPerformanceLedger())
    with pytest.raises(ValueError, match="only the over_2_5 market"):
        publisher.publish(
            report_date_wat="2026-12-16",
            report_type="omegaplus_over25",
            published_at_utc=PUBLISHED,
            selections=[selection(market="home_win", selection="Home win")],
            source_manifest={"fixture_provider": "provider-a"},
        )


def test_publisher_rejects_missing_source_evidence_and_duplicate_fixture_market():
    publisher = DailyReportPublisher(PredictionPerformanceLedger())
    base = {
        "report_date_wat": "2026-12-16",
        "report_type": "daily_deep_picks",
        "published_at_utc": PUBLISHED,
        "source_manifest": {"fixture_provider": "provider-a"},
    }
    with pytest.raises(ValueError, match="source_refs"):
        publisher.publish(**base, selections=[selection(source_refs=[])])
    with pytest.raises(ValueError, match="duplicate fixture and market"):
        publisher.publish(**base, selections=[selection(), selection()])


def test_changed_selection_set_gets_new_immutable_report_identity():
    publisher = DailyReportPublisher(PredictionPerformanceLedger())
    args = {
        "report_date_wat": "2026-12-16",
        "report_type": "omegaplus_over25",
        "published_at_utc": PUBLISHED,
        "source_manifest": {"fixture_provider": "provider-a"},
    }
    first = publisher.publish(**args, selections=[selection()])
    changed = publisher.publish(
        **args, selections=[selection(), selection(
            match_id="match-002", home_team="Gamma FC", away_team="Delta FC",
            source_refs=["fixture-provider:match-002"],
        )]
    )
    assert first["report_id"] != changed["report_id"]
    assert first["selection_count"] == 1
    assert changed["selection_count"] == 2


def test_publisher_rejects_publication_timestamp_outside_nigeria_report_date():
    publisher = DailyReportPublisher(PredictionPerformanceLedger())
    with pytest.raises(ValueError, match="Africa/Lagos"):
        publisher.publish(
            report_date_wat="2026-12-16",
            report_type="omegaplus_over25",
            published_at_utc=datetime(2026, 12, 15, 22, 0, tzinfo=timezone.utc),
            selections=[selection()],
            source_manifest={"fixture_provider": "provider-a"},
        )

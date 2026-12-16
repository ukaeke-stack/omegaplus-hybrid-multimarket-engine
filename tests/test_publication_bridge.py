from datetime import datetime, timezone

import pytest

from omegaplus_engine.reporting.publication_bridge import (
    publish_prediction_report,
)


class RecordingLedger:
    def __init__(self):
        self.kwargs = None

    def publish_report(self, **kwargs):
        self.kwargs = kwargs
        return {"status": "report_published", "report_id": kwargs["report_id"]}


def report():
    return {
        "report_id": "omegaplus-over25-2026-12-16-v1",
        "report_date_wat": "2026-12-16",
        "report_type": "omegaplus_over25",
        "published_at_utc": "2026-12-16T00:30:00Z",
        "source_manifest": {"fixture_source": "verified-source-ref"},
        "selections": [
            {
                "selection_id": "selection-001",
                "match_id": "fixture-001",
                "competition": "Example Premier Division",
                "home_team": "Home FC",
                "away_team": "Away FC",
                "kickoff_utc": "2026-12-16T15:00:00Z",
                "market": "over_2_5",
                "selection": "Over 2.5 goals",
                "confidence_pct": 72.5,
                "source_refs": ["fixture-source-ref", "stats-source-ref"],
            }
        ],
    }


def test_bridge_maps_finalized_report_into_ledger_contract():
    ledger = RecordingLedger()

    result = publish_prediction_report(ledger, report())

    assert result == {
        "status": "report_published",
        "report_id": "omegaplus-over25-2026-12-16-v1",
    }
    assert ledger.kwargs["report_date_wat"] == "2026-12-16"
    assert ledger.kwargs["published_at_utc"] == datetime(
        2026, 12, 16, 0, 30, tzinfo=timezone.utc
    )
    selection = ledger.kwargs["selections"][0]
    assert selection["kickoff_utc"] == datetime(
        2026, 12, 16, 15, 0, tzinfo=timezone.utc
    )
    assert selection["market"] == "over_2_5"
    assert selection["source_refs"] == [
        "fixture-source-ref",
        "stats-source-ref",
    ]
    assert ledger.kwargs["source_manifest"] == {
        "fixture_source": "verified-source-ref"
    }


def test_bridge_rejects_missing_report_fields_before_ledger_write():
    ledger = RecordingLedger()

    with pytest.raises(ValueError, match="report is missing"):
        publish_prediction_report(ledger, {"report_id": "incomplete"})

    assert ledger.kwargs is None


def test_bridge_rejects_naive_publication_timestamp():
    ledger = RecordingLedger()
    payload = report()
    payload["published_at_utc"] = "2026-12-16T00:30:00"

    with pytest.raises(ValueError, match="timezone offset"):
        publish_prediction_report(ledger, payload)

    assert ledger.kwargs is None


def test_bridge_rejects_naive_kickoff_timestamp():
    ledger = RecordingLedger()
    payload = report()
    payload["selections"][0]["kickoff_utc"] = "2026-12-16T15:00:00"

    with pytest.raises(ValueError, match="timezone offset"):
        publish_prediction_report(ledger, payload)

    assert ledger.kwargs is None


def test_bridge_rejects_incomplete_selection_before_ledger_write():
    ledger = RecordingLedger()
    payload = report()
    payload["selections"][0].pop("match_id")

    with pytest.raises(ValueError, match="missing required fields"):
        publish_prediction_report(ledger, payload)

    assert ledger.kwargs is None

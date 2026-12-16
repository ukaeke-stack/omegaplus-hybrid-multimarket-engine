from datetime import datetime, timezone

import pytest

from omegaplus_engine.reporting import publish_prediction_report


class RecordingLedger:
    def __init__(self):
        self.kwargs = None

    def publish_report(self, **kwargs):
        self.kwargs = kwargs
        return {"status": "report_published", "report_id": kwargs["report_id"]}


def sample_report():
    return {
        "report_id": "omegaplus-over25-2026-12-16-v1",
        "report_date_wat": "2026-12-16",
        "report_type": "omegaplus_over25",
        "published_at_utc": "2026-12-16T00:30:00Z",
        "source_manifest": {"fixture_source": "verified-source-ref"},
        "selections": [{
            "selection_id": "selection-001",
            "match_id": "fixture-001",
            "competition": "Example Premier Division",
            "home_team": "Home FC",
            "away_team": "Away FC",
            "kickoff_utc": "2026-12-16T15:00:00Z",
            "market": "over_2_5",
            "selection": "Over 2.5 goals",
            "confidence_pct": 72.5,
            "source_refs": ["fixture-source-001"],
        }],
    }


def test_publication_bridge_preserves_identity_times_and_sources():
    ledger = RecordingLedger()
    result = publish_prediction_report(ledger, sample_report())

    assert result["status"] == "report_published"
    assert ledger.kwargs["report_id"] == "omegaplus-over25-2026-12-16-v1"
    assert ledger.kwargs["published_at_utc"] == datetime(2026, 12, 16, 0, 30, tzinfo=timezone.utc)
    assert ledger.kwargs["selections"][0]["kickoff_utc"] == datetime(
        2026, 12, 16, 15, 0, tzinfo=timezone.utc
    )
    assert ledger.kwargs["selections"][0]["source_refs"] == ["fixture-source-001"]
    assert ledger.kwargs["source_manifest"] == {"fixture_source": "verified-source-ref"}


def test_publication_bridge_rejects_naive_timestamp():
    report = sample_report()
    report["published_at_utc"] = "2026-12-16T00:30:00"
    with pytest.raises(ValueError, match="timezone offset"):
        publish_prediction_report(RecordingLedger(), report)


def test_publication_bridge_rejects_missing_selection_fields():
    report = sample_report()
    del report["selections"][0]["competition"]
    with pytest.raises(ValueError, match="competition"):
        publish_prediction_report(RecordingLedger(), report)


def test_publication_bridge_rejects_invalid_source_manifest():
    report = sample_report()
    report["source_manifest"] = []
    with pytest.raises(ValueError, match="source_manifest"):
        publish_prediction_report(RecordingLedger(), report)


def test_omegaplus_bridge_rejects_non_over25_market():
    report = sample_report()
    report["selections"][0]["market"] = "home_win"
    with pytest.raises(ValueError, match="only the over_2_5 market"):
        publish_prediction_report(RecordingLedger(), report)


def test_publication_bridge_requires_source_evidence():
    report = sample_report()
    report["source_manifest"] = {}
    with pytest.raises(ValueError, match="source_manifest"):
        publish_prediction_report(RecordingLedger(), report)

    report = sample_report()
    report["selections"][0]["source_refs"] = []
    with pytest.raises(ValueError, match="source_refs"):
        publish_prediction_report(RecordingLedger(), report)

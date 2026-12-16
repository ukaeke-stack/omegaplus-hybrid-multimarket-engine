from omegaplus_engine.reporting import PredictionPerformanceLedger
from omegaplus_engine.reporting.daily_publication import publish_daily_report, render_daily_report
import pytest

def actual_report():
    return {
        "report_id": "daily-2026-12-16-001",
        "report_date_wat": "2026-12-16",
        "report_type": "OMEGAPLUS DAILY RESEARCH REPORT",
        "published_at_utc": "2026-12-16T07:00:00Z",
        "source_manifest": {"fixture_source": "verified-source:feed-17", "prediction_run": "run-actual-001"},
        "selections": [{
            "selection_id": "selection-actual-001", "match_id": "fixture-actual-001",
            "competition": "Senior First Division", "home_team": "Example Home",
            "away_team": "Example Away", "kickoff_utc": "2026-12-16T15:00:00Z",
            "market": "over_2_5", "selection": "Over 2.5 goals",
            "confidence_pct": 71.2,
            "source_refs": ["fixture-provider:fixture-actual-001", "model-run:run-actual-001"],
        }],
    }

def test_publication_writes_exact_report_and_records_ledger(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "ledger.sqlite")
    report = actual_report()
    target = tmp_path / "reports" / "daily.md"
    result = publish_daily_report(report, destination=target, ledger=ledger)
    assert result["publication_status"] == "published"
    assert result["ledger_status"] == "report_published"
    assert "Example Home vs Example Away" in target.read_text(encoding="utf-8")
    history = ledger.report_history(report["report_id"])
    assert history["selections"][0]["selection_id"] == "selection-actual-001"

def test_identical_retry_is_idempotent(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "ledger.sqlite")
    report = actual_report()
    first = publish_daily_report(report, destination=tmp_path / "daily.md", ledger=ledger)
    second = publish_daily_report(report, destination=tmp_path / "daily.md", ledger=ledger)
    assert first["report_fingerprint"] == second["report_fingerprint"]
    assert second["ledger_status"] == "existing_report_reused"

def test_changed_report_rejected_without_overwriting_existing_file(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "ledger.sqlite")
    report = actual_report()
    target = tmp_path / "daily.md"
    publish_daily_report(report, destination=target, ledger=ledger)
    original = target.read_text(encoding="utf-8")
    changed = actual_report()
    changed["selections"][0]["confidence_pct"] = 99.0
    with pytest.raises(ValueError, match="report_id already exists with different published content"):
        publish_daily_report(changed, destination=target, ledger=ledger)
    assert target.read_text(encoding="utf-8") == original

@pytest.mark.parametrize("mutate, message", [
    (lambda r: r.update(source_manifest={}), "source_manifest must contain verified source provenance"),
    (lambda r: r.update(selections=[]), "selections must contain at least one actual prediction"),
    (lambda r: r["selections"][0].update(source_refs=[]), "every selection must include at least one source reference"),
    (lambda r: r.update(report_date_wat="2026-02-30"), "report_date_wat must be an ISO calendar date"),
    (lambda r: r.update(published_at_utc="2026-12-16T23:30:00Z"), "published_at_utc must fall on report_date_wat"),
])
def test_rejects_missing_provenance_and_invalid_dates(tmp_path, mutate, message):
    report = actual_report()
    mutate(report)
    with pytest.raises(ValueError, match=message):
        render_daily_report(report)


def test_publication_rejects_credentials_in_nested_source_manifest(tmp_path):
    ledger = PredictionPerformanceLedger(tmp_path / "ledger.sqlite")
    report = actual_report()
    report["source_manifest"]["provider"] = {"access_token": "never-persist"}
    with pytest.raises(ValueError, match="credential-like field"):
        publish_daily_report(report, destination=tmp_path / "daily.md", ledger=ledger)
    assert ledger.list_reports() == []

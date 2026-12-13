import json
from datetime import datetime, timezone

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.quality import audit_dataset
from omegaplus_engine.data.report import (
    render_markdown_report,
    write_json_report,
    write_markdown_report,
)


def test_report_exports_include_counts_and_utc_dates(tmp_path):
    row = MatchRecord(
        match_id="m-1",
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
        competition="Example League",
        home_team="Home FC",
        away_team="Away FC",
        home_goals=2,
        away_goals=1,
        source="provider-a",
        retrieved_at_utc=datetime(2025, 8, 2, tzinfo=timezone.utc),
    )
    report = audit_dataset([row])
    json_path = write_json_report(report, tmp_path / "nested" / "quality.json")
    md_path = write_markdown_report(report, tmp_path / "quality.md")

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["row_count"] == 1
    assert payload["earliest_kickoff"] == "2025-08-01T15:00:00Z"
    assert "provider-a" in md_path.read_text(encoding="utf-8")
    assert "Over 2.5 rate: 100.000%" in render_markdown_report(report)


def test_empty_report_renders_without_division_error():
    report = audit_dataset([])
    assert "Over 2.5 rate: n/a" in render_markdown_report(report)

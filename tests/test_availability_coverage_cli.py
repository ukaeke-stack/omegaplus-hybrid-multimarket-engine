from datetime import date, datetime, timezone
import json

from omegaplus_engine.data.availability import ResultAvailability
from omegaplus_engine.data.availability_coverage_cli import main
from omegaplus_engine.data.schema_v2 import CanonicalMatchV2, write_v2_snapshot
from omegaplus_engine.data.availability import write_availability_ledger


NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)


def fixture(match_id):
    return CanonicalMatchV2(
        match_id=match_id,
        competition_id="league-1",
        competition_name="Example League",
        country="Example",
        season="2025",
        round=None,
        match_date=date(2025, 8, 1),
        kickoff_utc=datetime(2025, 8, 1, 15, tzinfo=timezone.utc),
        date_precision="timestamp",
        home_team=f"Home {match_id}",
        away_team=f"Away {match_id}",
        home_goals=1,
        away_goals=0,
        source="canonical-import",
        retrieved_at_utc=NOW,
        upstream_source="Example",
        upstream_source_url="https://example.org",
        upstream_licence="CC0",
    )


def test_cli_reports_coverage_without_fabricating_missing_evidence(tmp_path):
    matches = tmp_path / "matches.csv"
    ledger = tmp_path / "availability.csv"
    output = tmp_path / "coverage.json"
    write_v2_snapshot([fixture("m1"), fixture("m2")], matches)
    write_availability_ledger([
        ResultAvailability(
            match_id="m1",
            version_id="v1",
            result_available_at_utc=datetime(2025, 8, 1, 17, tzinfo=timezone.utc),
            retrieved_at_utc=NOW,
            availability_method="archived_observation",
            evidence_ref="https://archive.example/m1/v1",
            provider="example",
        ),
        ResultAvailability(
            match_id="orphan-match",
            version_id="v1",
            result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
            retrieved_at_utc=NOW,
            availability_method="provider_timestamp",
            evidence_ref="https://archive.example/orphan-match/v1",
            provider="example",
        ),
    ], ledger)

    assert main([
        "--matches", str(matches),
        "--availability", str(ledger),
        "--output", str(output),
    ]) == 0

    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["fixture_count"] == 2
    assert report["covered_fixture_count"] == 1
    assert report["missing_fixture_count"] == 1
    assert report["orphan_fixture_count"] == 1
    assert report["coverage_rate"] == 0.5
    assert report["method_counts"] == {"archived_observation": 1}

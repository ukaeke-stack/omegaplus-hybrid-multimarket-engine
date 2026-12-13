import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.adapters import CanonicalCsvAdapter
from omegaplus_engine.data.pipeline import import_registered_source
from omegaplus_engine.data.snapshot import verify_canonical_snapshot, write_canonical_snapshot


HEADER = (
    "match_id,kickoff_utc,competition,home_team,away_team,home_goals,"
    "away_goals,source,retrieved_at_utc\n"
)
ROW = (
    "m1,2025-08-01T15:00:00Z,League,Home,Away,2,1,demo,"
    "2025-08-02T00:00:00Z\n"
)


def _registry(path, enabled=True):
    path.write_text(json.dumps([{
        "source_id": "demo",
        "provider_name": "Demo CSV",
        "source_type": "public_dataset",
        "enabled": enabled,
    }]), encoding="utf-8")


def test_registered_csv_import_writes_verified_snapshot_and_reports(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text(HEADER + ROW, encoding="utf-8")
    registry = tmp_path / "sources.json"
    _registry(registry)

    result = import_registered_source(
        CanonicalCsvAdapter("demo", source), registry, tmp_path / "artifacts"
    )

    assert result.row_count == 1
    assert result.dataset_path.is_file()
    manifest = json.loads(result.manifest_path.read_text(encoding="utf-8"))
    assert manifest["source_id"] == "demo"
    assert manifest["row_count"] == 1
    assert len(manifest["source_sha256"]) == 64
    assert len(manifest["canonical_records_sha256"]) == 64
    assert result.quality_json_path.is_file()
    assert "League" in result.quality_markdown_path.read_text(encoding="utf-8")


def test_import_fails_closed_for_disabled_source(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text(HEADER + ROW, encoding="utf-8")
    registry = tmp_path / "sources.json"
    _registry(registry, enabled=False)

    with pytest.raises(ValueError, match="source is disabled"):
        import_registered_source(CanonicalCsvAdapter("demo", source), registry, tmp_path / "out")


def test_adapter_rejects_mismatched_source_provenance(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text(HEADER + ROW.replace(",demo,", ",other,"), encoding="utf-8")
    with pytest.raises(ValueError, match="source field must match"):
        CanonicalCsvAdapter("demo", source).fetch_matches()


def test_snapshot_round_trip_and_tamper_detection(tmp_path):
    from omegaplus_engine.data.ingest import load_matches_csv

    source = tmp_path / "input.csv"
    source.write_text(HEADER + ROW, encoding="utf-8")
    records = load_matches_csv(source)
    snapshot = write_canonical_snapshot(records, tmp_path / "snapshot.csv")
    verify_canonical_snapshot(snapshot, records)
    snapshot.write_text(snapshot.read_text(encoding="utf-8").replace(",2,1,", ",0,0,"), encoding="utf-8")
    with pytest.raises(ValueError, match="snapshot verification"):
        verify_canonical_snapshot(snapshot, records)

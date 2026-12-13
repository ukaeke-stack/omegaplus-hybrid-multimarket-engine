from datetime import datetime, timezone
import json

import pytest

from omegaplus_engine.data.ingest import parse_match_rows
from omegaplus_engine.data.manifest import build_import_manifest, write_import_manifest


def test_manifest_records_hash_schema_and_quality(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("fixture export bytes", encoding="utf-8")
    records = parse_match_rows([{
        "match_id": "provider-1",
        "kickoff_utc": "2025-08-01T15:00:00Z",
        "competition": "Example League",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "home_goals": "2",
        "away_goals": "1",
        "source": "provider-a",
        "retrieved_at_utc": "2025-08-02T00:00:00Z",
    }])
    manifest = build_import_manifest(
        source,
        records,
        source_id="provider-a",
        ingested_at_utc=datetime(2025, 8, 3, tzinfo=timezone.utc),
    )
    assert manifest["schema_version"] == "canonical-match-v1"
    assert len(manifest["source_sha256"]) == 64
    assert manifest["row_count"] == 1
    assert manifest["quality"]["over_2_5_count"] == 1
    output = write_import_manifest(manifest, tmp_path / "out" / "manifest.json")
    assert json.loads(output.read_text()) == manifest


def test_manifest_rejects_blank_source_id(tmp_path):
    source = tmp_path / "data.csv"
    source.write_text("data", encoding="utf-8")
    with pytest.raises(ValueError, match="source_id"):
        build_import_manifest(source, [], source_id=" ")

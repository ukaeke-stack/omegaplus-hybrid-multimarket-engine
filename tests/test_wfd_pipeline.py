import hashlib
import json

import pytest

from omegaplus_engine.data.schema_v2 import read_v2_snapshot
from omegaplus_engine.data.wfd_pipeline import import_registered_wfd_release


HEADER = (
    "competition_id,competition_name,country,season,round,date,home_team,away_team,"
    "home_goals,away_goals,upstream_source,upstream_source_url,upstream_licence\n"
)
ROWS = (
    "eng1,Example League,England,2024-25,1,2024-08-01,Home FC,Away FC,2,1,"
    "Open source,https://example.org/match,CC0\n"
    "eng1,Example League,England,2024-25,2,2024-08-08T19:30:00Z,Home FC,Away FC,1,1,"
    "Open source,https://example.org/match2,CC BY 4.0\n"
)


def write_registry(path, enabled=True):
    path.write_text(json.dumps([{
        "source_id": "world_football_database_v1",
        "provider_name": "World Football Database",
        "source_type": "public_dataset",
        "enabled": enabled,
    }]), encoding="utf-8")


def test_wfd_pipeline_preserves_date_precision_and_row_licences(tmp_path):
    source = tmp_path / "wfd.csv"
    source.write_text(HEADER + ROWS, encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    registry = tmp_path / "registry.json"
    write_registry(registry)

    count, snapshot_path, manifest_path = import_registered_wfd_release(
        source,
        digest,
        registry,
        tmp_path / "out",
        approved_training_licences=("CC0",),
    )

    records = read_v2_snapshot(snapshot_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert count == 2
    assert records[0].date_precision == "date"
    assert records[0].kickoff_utc is None
    assert records[1].date_precision == "timestamp"
    assert records[1].kickoff_utc is not None
    assert records[0].upstream_licence == "CC0"
    assert records[1].upstream_licence == "CC BY 4.0"
    assert records[0].source_row_number == 2
    assert records[1].source_row_number == 3
    assert manifest["row_licence_audit"]["training_eligible_row_count"] == 1
    assert manifest["row_licence_audit"]["training_review_required_row_count"] == 1
    assert manifest["source_sha256"] == digest
    assert manifest["canonical_snapshot_file"] == snapshot_path.name


def test_wfd_pipeline_rejects_disabled_source(tmp_path):
    source = tmp_path / "wfd.csv"
    source.write_text(HEADER + ROWS, encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    registry = tmp_path / "registry.json"
    write_registry(registry, enabled=False)

    with pytest.raises(ValueError, match="source is disabled"):
        import_registered_wfd_release(
            source, digest, registry, tmp_path / "out"
        )


def test_wfd_pipeline_rejects_unverified_checksum(tmp_path):
    source = tmp_path / "wfd.csv"
    source.write_text(HEADER + ROWS, encoding="utf-8")
    registry = tmp_path / "registry.json"
    write_registry(registry)

    with pytest.raises(ValueError, match="SHA-256"):
        import_registered_wfd_release(
            source, "0" * 64, registry, tmp_path / "out"
        )


def test_wfd_pipeline_defaults_to_zero_training_eligible_rows(tmp_path):
    source = tmp_path / "wfd.csv"
    source.write_text(HEADER + ROWS, encoding="utf-8")
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    registry = tmp_path / "registry.json"
    write_registry(registry)

    _, _, manifest_path = import_registered_wfd_release(
        source, digest, registry, tmp_path / "out"
    )

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["row_licence_audit"]["training_eligible_row_count"] == 0

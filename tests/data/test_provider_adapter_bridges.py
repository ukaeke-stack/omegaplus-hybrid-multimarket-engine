import csv
import hashlib
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.provider_adapter_bridges import (
    openfootball_batch_adapter,
    world_football_database_adapter,
)
from omegaplus_engine.data.source_registry import DataSource


def source(source_id, provider):
    return DataSource(
        source_id=source_id,
        provider_name=provider,
        source_type="public_dataset",
        enabled=True,
    )


def test_openfootball_bridge_binds_pinned_batch_to_registered_source(tmp_path):
    batch = tmp_path / "batch.jsonl"
    batch.write_text(
        '{"match_id":"row-1","competition":"Nigeria Premier League",'
        '"timezone_status":"unknown_source_local_timezone",'
        '"kickoff_local":"2025-01-02","home_team":"Home FC",'
        '"away_team":"Away FC","home_goals":2,"away_goals":1,'
        '"source_path":"africa/nigeria/2024-25_ng1.txt","source_line":7}\n',
        encoding="utf-8",
    )
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        '{"source_id":"openfootball_world","commit":"'
        + "a" * 40
        + '"}',
        encoding="utf-8",
    )
    mapping = tmp_path / "competition-map.json"
    mapping.write_text(
        '{"Nigeria Premier League":{"competition_id":"nga1",'
        '"country":"Nigeria","season":"2024-25"}}',
        encoding="utf-8",
    )
    adapter = openfootball_batch_adapter(
        jsonl_path=batch,
        manifest_path=manifest,
        competition_map_path=mapping,
        retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
        upstream_licence="CC0-1.0",
    )
    records = adapter(source("openfootball_world", "OpenFootball World"))
    assert len(records) == 1
    assert records[0].source == "openfootball_world"
    assert records[0].kickoff_utc is None
    assert records[0].date_precision == "date"


def test_openfootball_bridge_rejects_wrong_registry_source(tmp_path):
    adapter = openfootball_batch_adapter(
        jsonl_path=tmp_path / "batch.jsonl",
        manifest_path=tmp_path / "manifest.json",
        competition_map_path=tmp_path / "map.json",
        retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
        upstream_licence="review pending",
    )
    with pytest.raises(ValueError, match="requires source_id"):
        adapter(source("other", "Other"))


def test_wfd_bridge_converts_pinned_date_only_rows(tmp_path):
    path = tmp_path / "wfd.csv"
    fields = [
        "competition_id", "competition_name", "country", "season", "date",
        "home_team", "away_team", "home_goals", "away_goals",
        "upstream_source", "upstream_source_url", "upstream_licence",
    ]
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerow({
            "competition_id": "nga1",
            "competition_name": "Nigeria Premier League",
            "country": "Nigeria",
            "season": "2024-25",
            "date": "2025-01-02",
            "home_team": "Home FC",
            "away_team": "Away FC",
            "home_goals": 2,
            "away_goals": 1,
            "upstream_source": "World Football Database",
            "upstream_source_url": "https://example.org/source",
            "upstream_licence": "CC BY 4.0",
        })
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    adapter = world_football_database_adapter(
        csv_path=path,
        expected_sha256=digest,
        retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
    )
    records = adapter(source("world_football_database_v1", "World Football Database"))
    assert len(records) == 1
    assert records[0].source == "world_football_database_v1"
    assert records[0].date_precision == "date"
    assert records[0].kickoff_utc is None


def test_wfd_bridge_rejects_wrong_registry_source(tmp_path):
    adapter = world_football_database_adapter(
        csv_path=tmp_path / "wfd.csv",
        expected_sha256="0" * 64,
        retrieved_at_utc=datetime(2026, 12, 15, tzinfo=timezone.utc),
    )
    with pytest.raises(ValueError, match="requires source_id"):
        adapter(source("other", "Other"))

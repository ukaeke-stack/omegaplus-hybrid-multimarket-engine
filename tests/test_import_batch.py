import hashlib
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.import_batch import MatchImportBatch, load_match_import_batch
from omegaplus_engine.data.source_manifest import SourceFileManifest


NOW = datetime(2026, 12, 13, 12, tzinfo=timezone.utc)
HEADER = (
    "match_id,kickoff_utc,competition,home_team,away_team,"
    "home_goals,away_goals,source,retrieved_at_utc\n"
)
ROW = (
    "match-1,2025-08-01T15:00:00Z,Example League,Home FC,Away FC,"
    "2,1,provider-a,2025-08-02T00:00:00Z\n"
)


def test_import_batch_binds_parsed_records_to_source_fingerprint(tmp_path):
    source = tmp_path / "matches.csv"
    content = (HEADER + ROW).encode()
    source.write_bytes(content)

    batch = load_match_import_batch(
        source, provider="provider-a", retrieved_at_utc=NOW
    )

    assert len(batch.records) == 1
    assert batch.records[0].match_id == "match-1"
    assert batch.manifest.record_count == 1
    assert batch.manifest.sha256 == hashlib.sha256(content).hexdigest()
    assert batch.manifest.byte_size == len(content)


def test_import_batch_is_immutable(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text(HEADER + ROW, encoding="utf-8")

    batch = load_match_import_batch(
        source, provider="provider-a", retrieved_at_utc=NOW
    )
    with pytest.raises((AttributeError, TypeError)):
        batch.records = ()


def test_batch_rejects_manifest_record_count_mismatch():
    manifest = SourceFileManifest(
        provider="provider-a",
        file_name="matches.csv",
        sha256="0" * 64,
        byte_size=10,
        retrieved_at_utc=NOW,
        record_count=2,
    )
    with pytest.raises(ValueError, match="must equal"):
        MatchImportBatch(manifest=manifest, records=())


def test_import_batch_rejects_invalid_csv_without_creating_batch(tmp_path):
    source = tmp_path / "invalid.csv"
    source.write_text("not,a,canonical,csv\n", encoding="utf-8")

    with pytest.raises(ValueError, match="missing required column"):
        load_match_import_batch(
            source, provider="provider-a", retrieved_at_utc=NOW
        )

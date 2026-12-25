import json
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.manifest import (
    build_import_manifest,
    canonical_records_sha256,
    verify_import_manifest,
)


def _record(score=2):
    kickoff = datetime(2025, 8, 1, 15, tzinfo=timezone.utc)
    return MatchRecord("m1", kickoff, "League", "Home", "Away", score, 1,
                       "provider", datetime(2025, 8, 2, tzinfo=timezone.utc))


def test_canonical_hash_is_stable_independent_of_input_order():
    first, second = _record(), MatchRecord(
        "m2", datetime(2025, 8, 2, tzinfo=timezone.utc), "League", "A", "B",
        0, 0, "provider", datetime(2025, 8, 3, tzinfo=timezone.utc)
    )
    assert canonical_records_sha256([first, second]) == canonical_records_sha256([second, first])


def test_manifest_verifies_original_source_and_normalized_records(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\n1,2\n", encoding="utf-8")
    records = [_record()]
    manifest = build_import_manifest(
        source, records, source_id="provider",
        ingested_at_utc=datetime(2025, 8, 3, tzinfo=timezone.utc),
    )
    assert len(manifest["canonical_records_sha256"]) == 64
    verify_import_manifest(manifest, source, records, expected_source_id="provider")


def test_verification_rejects_changed_source_bytes(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("original", encoding="utf-8")
    manifest = build_import_manifest(source, [_record()], source_id="provider")
    source.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="source file SHA-256"):
        verify_import_manifest(manifest, source, [_record()])


def test_verification_rejects_changed_normalized_records(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("same", encoding="utf-8")
    manifest = build_import_manifest(source, [_record()], source_id="provider")
    with pytest.raises(ValueError, match="canonical record SHA-256"):
        verify_import_manifest(manifest, source, [_record(score=0)])


def test_verification_rejects_wrong_source_identity(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("same", encoding="utf-8")
    manifest = build_import_manifest(source, [_record()], source_id="provider")
    with pytest.raises(ValueError, match="source_id"):
        verify_import_manifest(manifest, source, [_record()], expected_source_id="other")

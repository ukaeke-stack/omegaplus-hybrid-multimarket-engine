import json
from dataclasses import replace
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



def test_canonical_hash_includes_result_availability_and_evidence_lineage():
    base = _record()
    available = replace(
        base,
        result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        result_availability_evidence_ids=("evidence-1",),
    )
    changed_time = replace(
        available,
        result_available_at_utc=datetime(2025, 8, 1, 18, 1, tzinfo=timezone.utc),
    )
    changed_evidence = replace(
        available, result_availability_evidence_ids=("evidence-2",)
    )
    baseline_hash = canonical_records_sha256([base])
    assert canonical_records_sha256([available]) != baseline_hash
    assert canonical_records_sha256([changed_time]) != canonical_records_sha256([available])
    assert canonical_records_sha256([changed_evidence]) != canonical_records_sha256([available])


def test_manifest_reports_availability_lineage_counts(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\n1,2\n", encoding="utf-8")
    evidenced = replace(
        _record(),
        result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        result_availability_evidence_ids=("evidence-1", "evidence-2"),
    )
    manifest = build_import_manifest(source, [evidenced, _record(score=0)], source_id="provider")
    assert manifest["result_availability"] == {
        "records_with_observed_availability": 1,
        "records_with_evidence_references": 1,
        "records_without_availability": 1,
    }

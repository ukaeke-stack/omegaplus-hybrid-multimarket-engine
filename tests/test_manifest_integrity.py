import json
from dataclasses import replace
from datetime import datetime, timezone

import pytest

from omegaplus_engine.data.ingest import MatchRecord
from omegaplus_engine.data.result_availability_evidence import ResultAvailabilityEvidence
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
    evidence = [
        _availability_evidence(),
        replace(_availability_evidence(), evidence_id="evidence-2"),
    ]
    manifest = build_import_manifest(
        source, [evidenced, _record(score=0)], source_id="provider",
        availability_evidence=evidence,
    )
    assert manifest["result_availability"] == {
        "records_with_observed_availability": 1,
        "records_with_evidence_references": 1,
        "records_without_availability": 1,
    }



def _availability_evidence():
    observed = datetime(2025, 8, 1, 18, tzinfo=timezone.utc)
    retrieved = observed.replace(minute=5)
    return ResultAvailabilityEvidence(
        evidence_id="evidence-1", match_id="m1", source_name="Official",
        canonical_url="https://example.org/m1", observed_at_utc=observed,
        timestamp_kind="exact_publication", retrieved_at_utc=retrieved,
        raw_evidence_ref="archive://m1", raw_sha256="a" * 64,
        parser_version="1", licence_basis="review required",
        adjudication_status="accepted", adjudicated_by="reviewer",
        adjudicated_at_utc=retrieved.replace(minute=6),
        licence_status="approved", licence_reference="licence-review:case-1",
        licence_reviewed_by="licence-reviewer",
        licence_reviewed_at_utc=retrieved.replace(minute=7),
    )


def test_manifest_binds_evidence_ledger_hash_and_references(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\\n1,2\\n", encoding="utf-8")
    record = replace(
        _record(),
        result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        result_availability_evidence_ids=("evidence-1",),
    )
    evidence = [_availability_evidence()]
    manifest = build_import_manifest(
        source, [record], source_id="provider", availability_evidence=evidence
    )
    assert manifest["result_availability_evidence_ledger"]["provided"] is True
    assert manifest["result_availability_evidence_ledger"]["record_count"] == 1
    verify_import_manifest(manifest, source, [record], availability_evidence=evidence)


def test_manifest_rejects_missing_or_mismatched_evidence_references(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\\n1,2\\n", encoding="utf-8")
    record = replace(
        _record(),
        result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        result_availability_evidence_ids=("missing",),
    )
    with pytest.raises(ValueError, match="missing availability evidence"):
        build_import_manifest(source, [record], source_id="provider", availability_evidence=[])


def test_manifest_verification_rejects_changed_evidence_ledger(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\\n1,2\\n", encoding="utf-8")
    record = replace(
        _record(),
        result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        result_availability_evidence_ids=("evidence-1",),
    )
    evidence = [_availability_evidence()]
    manifest = build_import_manifest(
        source, [record], source_id="provider", availability_evidence=evidence
    )
    changed = [replace(evidence[0], licence_basis="changed")]
    with pytest.raises(ValueError, match="ledger SHA-256"):
        verify_import_manifest(manifest, source, [record], availability_evidence=changed)


def test_manifest_rejects_availability_timestamp_not_supported_by_ledger(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\\n1,2\\n", encoding="utf-8")
    record = replace(
        _record(),
        result_available_at_utc=datetime(2025, 8, 1, 18, 1, tzinfo=timezone.utc),
        result_availability_evidence_ids=("evidence-1",),
    )
    with pytest.raises(ValueError, match="timestamp does not match"):
        build_import_manifest(
            source, [record], source_id="provider",
            availability_evidence=[_availability_evidence()],
        )


def test_manifest_rejects_nonaccepted_evidence_reference(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\\n1,2\\n", encoding="utf-8")
    record = replace(
        _record(),
        result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        result_availability_evidence_ids=("evidence-1",),
    )
    pending = replace(_availability_evidence(), adjudication_status="pending",
                      adjudicated_by=None, adjudicated_at_utc=None)
    with pytest.raises(ValueError, match="not accepted exact-publication"):
        build_import_manifest(
            source, [record], source_id="provider", availability_evidence=[pending]
        )

def test_manifest_verification_rejects_removed_evidence_ledger_summary(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\\n1,2\\n", encoding="utf-8")
    record = replace(
        _record(),
        result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        result_availability_evidence_ids=("evidence-1",),
    )
    evidence = [_availability_evidence()]
    manifest = build_import_manifest(
        source, [record], source_id="provider", availability_evidence=evidence
    )
    del manifest["result_availability_evidence_ledger"]
    with pytest.raises(ValueError, match="summary is missing or malformed"):
        verify_import_manifest(manifest, source, [record], availability_evidence=evidence)


def test_manifest_verification_rejects_ledger_flag_downgrade(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\\n1,2\\n", encoding="utf-8")
    record = replace(
        _record(),
        result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        result_availability_evidence_ids=("evidence-1",),
    )
    evidence = [_availability_evidence()]
    manifest = build_import_manifest(
        source, [record], source_id="provider", availability_evidence=evidence
    )
    manifest["result_availability_evidence_ledger"] = {"provided": False}
    with pytest.raises(ValueError, match="omits required evidence ledger"):
        verify_import_manifest(manifest, source, [record], availability_evidence=evidence)


def test_manifest_verification_rejects_unknown_ledger_summary_fields(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\\n1,2\\n", encoding="utf-8")
    manifest = build_import_manifest(source, [_record()], source_id="provider")
    manifest["result_availability_evidence_ledger"]["unexpected"] = True
    with pytest.raises(ValueError, match="unexpected fields"):
        verify_import_manifest(manifest, source, [_record()])



def test_manifest_rejects_unreferenced_conflicting_evidence(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\\n1,2\\n", encoding="utf-8")
    record = replace(
        _record(),
        result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        result_availability_evidence_ids=("evidence-1",),
    )
    accepted = _availability_evidence()
    conflict = replace(
        accepted,
        evidence_id="evidence-conflict",
        adjudication_status="conflict",
        adjudicated_by=None,
        adjudicated_at_utc=None,
    )
    with pytest.raises(ValueError, match="conflicting result-availability evidence"):
        build_import_manifest(
            source, [record], source_id="provider",
            availability_evidence=[accepted, conflict],
        )


def test_manifest_rejects_unreferenced_accepted_exact_observation(tmp_path):
    source = tmp_path / "matches.csv"
    source.write_text("sample,data\\n1,2\\n", encoding="utf-8")
    record = replace(
        _record(),
        result_available_at_utc=datetime(2025, 8, 1, 18, tzinfo=timezone.utc),
        result_availability_evidence_ids=("evidence-1",),
    )
    accepted = _availability_evidence()
    second = replace(accepted, evidence_id="evidence-2")
    with pytest.raises(ValueError, match="exactly all accepted observations"):
        build_import_manifest(
            source, [record], source_id="provider",
            availability_evidence=[accepted, second],
        )

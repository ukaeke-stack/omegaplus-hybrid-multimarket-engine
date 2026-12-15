from datetime import datetime, timedelta, timezone
import json

import pytest

from omegaplus_engine.data.result_availability_evidence import ResultAvailabilityEvidence
from omegaplus_engine.data.result_availability_ledger import (
    LEDGER_SCHEMA_VERSION,
    canonical_evidence_ledger_sha256,
    load_evidence_ledger,
    serialize_evidence_ledger,
    write_evidence_ledger,
)

UTC = timezone.utc
OBSERVED = datetime(2025, 1, 1, 12, tzinfo=UTC)
RETRIEVED = OBSERVED + timedelta(minutes=5)


def evidence(**overrides):
    values = dict(
        evidence_id="ev-1", match_id="match-1", source_name="Official match centre",
        canonical_url="https://example.org/matches/1", observed_at_utc=OBSERVED,
        timestamp_kind="exact_publication", retrieved_at_utc=RETRIEVED,
        raw_evidence_ref="archive://sha256/abc", raw_sha256="a" * 64,
        parser_version="parser-1", licence_basis="public official record",
    )
    values.update(overrides)
    return ResultAvailabilityEvidence(**values)


def accepted_evidence(**overrides):
    values = dict(
        adjudication_status="accepted", adjudicated_by="reviewer-1",
        adjudicated_at_utc=RETRIEVED + timedelta(minutes=1),
        licence_status="approved", licence_reference="licence-review:case-1",
        licence_reviewed_by="licence-reviewer-1",
        licence_reviewed_at_utc=RETRIEVED + timedelta(minutes=2),
    )
    values.update(overrides)
    return evidence(**values)


def test_ledger_round_trip_preserves_all_adjudication_states(tmp_path):
    records = [
        evidence(),
        accepted_evidence(evidence_id="ev-accepted"),
        evidence(evidence_id="ev-rejected", adjudication_status="rejected"),
        evidence(evidence_id="ev-conflict", adjudication_status="conflict"),
    ]
    path = write_evidence_ledger(records, tmp_path / "nested" / "evidence.json")
    loaded = load_evidence_ledger(path)
    assert loaded == sorted(records, key=lambda item: item.evidence_id)
    assert canonical_evidence_ledger_sha256(loaded) == canonical_evidence_ledger_sha256(records)


def test_ledger_serialization_and_hash_are_order_independent():
    first, second = evidence(), evidence(evidence_id="ev-2", match_id="match-2")
    assert serialize_evidence_ledger([first, second]) == serialize_evidence_ledger([second, first])
    assert canonical_evidence_ledger_sha256([first, second]) == canonical_evidence_ledger_sha256([second, first])


def test_ledger_hash_changes_when_evidence_metadata_changes():
    original = accepted_evidence()
    changed = accepted_evidence(licence_basis="different documented basis")\n    changed_review = accepted_evidence(licence_reference="licence-review:other-case")
    assert canonical_evidence_ledger_sha256([original]) != canonical_evidence_ledger_sha256([changed])\n    assert canonical_evidence_ledger_sha256([original]) != canonical_evidence_ledger_sha256([changed_review])


def test_ledger_rejects_duplicate_evidence_ids():
    with pytest.raises(ValueError, match="duplicate evidence_id"):
        serialize_evidence_ledger([evidence(), evidence(match_id="other-match")])


def test_ledger_rejects_unsupported_schema_and_malformed_rows(tmp_path):
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps({"schema_version": "future", "records": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="unsupported evidence ledger"):
        load_evidence_ledger(path)
    path.write_text(json.dumps({"schema_version": LEDGER_SCHEMA_VERSION, "records": [None]}), encoding="utf-8")
    with pytest.raises(ValueError, match=r"records\[0\]"):
        load_evidence_ledger(path)


def test_ledger_rejects_timezone_naive_timestamp_on_reload(tmp_path):
    payload = json.loads(serialize_evidence_ledger([evidence()]))
    payload["records"][0]["observed_at_utc"] = "2025-01-01T12:00:00"
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="timezone"):
        load_evidence_ledger(path)


def test_ledger_rejects_unknown_envelope_and_record_fields(tmp_path):
    payload = json.loads(serialize_evidence_ledger([evidence()]))
    path = tmp_path / "evidence.json"

    payload["unexpected"] = "silently ignored before strict schema validation"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="envelope contains missing or unknown fields"):
        load_evidence_ledger(path)

    payload = json.loads(serialize_evidence_ledger([evidence()]))
    payload["records"][0]["unexpected"] = "not covered by the ledger digest"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="missing required or unknown fields"):
        load_evidence_ledger(path)


def test_ledger_rejects_missing_required_record_field(tmp_path):
    payload = json.loads(serialize_evidence_ledger([evidence()]))
    del payload["records"][0]["raw_sha256"]
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="missing required or unknown fields"):
        load_evidence_ledger(path)


def test_ledger_accepts_legacy_v1_record_without_optional_adjudication_fields(tmp_path):
    payload = json.loads(serialize_evidence_ledger([evidence()]))
    for field in ("adjudication_status", "adjudicated_by", "adjudicated_at_utc"):
        del payload["records"][0][field]
    path = tmp_path / "evidence.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    loaded = load_evidence_ledger(path)
    assert loaded == [evidence()]

import csv
import json
import importlib.util
from pathlib import Path

import pytest

MODULE_PATH = Path(__file__).resolve().parents[1] / "scripts" / "compile_availability_review_queue.py"
SPEC = importlib.util.spec_from_file_location("compile_availability_review_queue", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(MODULE)
compile_review_queue = MODULE.compile_review_queue

FIELDS = [
    "match_id", "kickoff_utc", "home_team", "away_team", "expected_score",
    "official_result_url", "retrieved_at_utc", "evidence_class",
    "availability_bound_at_utc", "snapshot_url", "capture_timestamp",
    "cdx_digest", "content_sha256", "content_bytes", "result_context",
    "parser_version", "review_status", "reviewer_id", "reviewed_at_utc",
    "review_note",
]


def row(**changes):
    value = {
        "match_id": "match-1",
        "kickoff_utc": "2025-05-11T12:15:00+00:00",
        "home_team": "Barcelona",
        "away_team": "Real Madrid",
        "expected_score": "4-3",
        "official_result_url": "https://www.example.org/match/1",
        "retrieved_at_utc": "2025-05-12T12:00:00+00:00",
        "evidence_class": "ARCHIVE_CAPTURE_UPPER_BOUND",
        "availability_bound_at_utc": "2025-05-11T20:00:00+00:00",
        "snapshot_url": "https://web.archive.org/web/20250511200000id_/https://www.example.org/match/1",
        "capture_timestamp": "20250511200000",
        "cdx_digest": "archive-digest-1",
        "content_sha256": "a" * 64,
        "content_bytes": "1234",
        "result_context": "barcelona 4-3 real madrid full time",
        "parser_version": "1.8.0",
        "review_status": "verified",
        "reviewer_id": "reviewer-1",
        "reviewed_at_utc": "2025-05-12T13:00:00+00:00",
        "review_note": "Checked archived page; fixture and final score confirmed.",
    }
    value.update(changes)
    return value


def write_queue(path: Path, rows):
    with path.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)


def test_compiles_only_human_verified_capture_evidence(tmp_path):
    queue = tmp_path / "review.csv"
    output = tmp_path / "compiled.json"
    write_queue(queue, [
        row(),
        row(match_id="match-2", review_status="pending", reviewer_id="", reviewed_at_utc="", review_note=""),
        row(match_id="match-3", review_status="no_candidate", evidence_class="", availability_bound_at_utc="", snapshot_url="", capture_timestamp="", cdx_digest="", content_sha256="", content_bytes="", result_context="", reviewer_id="", reviewed_at_utc="", review_note=""),
        row(match_id="match-4", review_status="rejected", reviewer_id="reviewer-2", reviewed_at_utc="2025-05-12T13:00:00+00:00", review_note="Wrong fixture."),
    ])
    result = compile_review_queue(queue, output)
    assert result["compiled_verified_evidence_count"] == 1
    assert result["review_counts"] == {
        "pending": 1, "no_candidate": 1, "rejected": 1, "verified": 1
    }
    assert result["strict_training_eligible_rows"] == 0
    saved = json.loads(output.read_text(encoding="utf-8"))
    evidence = saved["evidence"][0]["evidence"]
    assert evidence["evidence_class"] == "ARCHIVE_CAPTURE_UPPER_BOUND"
    assert evidence["review_status"] == "verified"
    assert evidence["archive_capture_at_utc"] == "2025-05-11T20:00:00+00:00"


@pytest.mark.parametrize("field,value", [
    ("reviewer_id", ""),
    ("reviewed_at_utc", ""),
    ("review_note", ""),
])
def test_verified_candidate_requires_complete_review_metadata(tmp_path, field, value):
    queue = tmp_path / "review.csv"
    write_queue(queue, [row(**{field: value})])
    with pytest.raises(ValueError, match="requires reviewer_id"):
        compile_review_queue(queue, tmp_path / "compiled.json")


def test_verified_candidate_rejects_mismatched_capture_timestamp(tmp_path):
    queue = tmp_path / "review.csv"
    write_queue(queue, [row(capture_timestamp="20250511200100")])
    with pytest.raises(ValueError, match="does not match"):
        compile_review_queue(queue, tmp_path / "compiled.json")


def test_verified_candidate_rejects_invalid_content_hash(tmp_path):
    queue = tmp_path / "review.csv"
    write_queue(queue, [row(content_sha256="not-a-hash")])
    with pytest.raises(ValueError, match="content_sha256"):
        compile_review_queue(queue, tmp_path / "compiled.json")


def test_verified_candidate_cannot_use_capture_after_retrieval(tmp_path):
    queue = tmp_path / "review.csv"
    write_queue(queue, [row(
        retrieved_at_utc="2025-05-11T19:00:00+00:00",
        availability_bound_at_utc="2025-05-11T20:00:00+00:00",
    )])
    with pytest.raises(ValueError, match="cannot be after retrieval"):
        compile_review_queue(queue, tmp_path / "compiled.json")


def test_review_queue_rejects_duplicate_match_ids_and_unknown_status(tmp_path):
    queue = tmp_path / "review.csv"
    write_queue(queue, [row(), row()])
    with pytest.raises(ValueError, match="duplicate match_id"):
        compile_review_queue(queue, tmp_path / "compiled.json")
    write_queue(queue, [row(review_status="approved")])
    with pytest.raises(ValueError, match="unsupported review_status"):
        compile_review_queue(queue, tmp_path / "compiled.json")


def test_review_queue_requires_all_columns(tmp_path):
    queue = tmp_path / "review.csv"
    queue.write_text("match_id,review_status\nmatch-1,pending\n", encoding="utf-8")
    with pytest.raises(ValueError, match="missing required columns"):
        compile_review_queue(queue, tmp_path / "compiled.json")


@pytest.mark.parametrize("changes, message", [
    ({"snapshot_url": "https://web.archive.org/web/20250511200000id_/https://evil.example/"}, "snapshot URL does not match"),
    ({"content_bytes": "0"}, "content_bytes must be positive"),
    ({"content_bytes": "not-a-number"}, "invalid content_bytes"),
    ({"kickoff_utc": "2025-05-11T21:00:00+00:00"}, "archive capture predates kickoff"),
])
def test_verified_candidate_binds_archive_metadata_to_fixture(changes, message, tmp_path):
    queue = tmp_path / "review.csv"
    write_queue(queue, [row(**changes)])
    with pytest.raises(ValueError, match=message):
        compile_review_queue(queue, tmp_path / "compiled.json")

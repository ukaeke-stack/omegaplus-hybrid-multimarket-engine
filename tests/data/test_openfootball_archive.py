import hashlib
import json
import zipfile

import pytest

from omegaplus_engine.data.openfootball_archive import process_archive


COMMIT = "b" * 40
REPOSITORY = "openfootball/world"
LICENSE = "CC0-1.0"
ARCHIVE_URL = f"https://codeload.github.com/openfootball/world/zip/{COMMIT}"
MATCH = """= Nigeria Professional League 2024/25

# Date       Mon Jan 01 2024 - Tue Dec 31 2024

  Mon Jan 01 2024
    16:00 Home FC v Away FC 2-1 (1-0)
    Postponed FC v Visitor FC ppd.
"""


def make_archive(tmp_path, members):
    archive = tmp_path / "openfootball.zip"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in members.items():
            zf.writestr(name, content)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    manifest = tmp_path / "openfootball.zip.manifest.json"
    manifest.write_text(json.dumps({
        "repository": REPOSITORY,
        "source_id": REPOSITORY,
        "commit": COMMIT,
        "archive_url": ARCHIVE_URL,
        "declared_repository_license": LICENSE,
        "archive_file": archive.name,
        "processing_status": "raw_archive_only_not_parsed_or_training_approved",
        "archive_sha256": digest,
    }), encoding="utf-8")
    return archive, manifest


def test_batch_parses_nested_competitions_and_writes_provenance(tmp_path):
    archive, manifest = make_archive(tmp_path, {
        "world/africa/nigeria/league.txt": MATCH,
        "world/europe/sample/league.txt": MATCH.replace("Nigeria Professional League", "Sample League"),
        "world/README.md": "not a match file",
    })
    output = tmp_path / "parsed.jsonl"
    report = process_archive(archive, manifest, output)
    rows = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert report["files_seen"] == 3
    assert report["files_parsed"] == 2
    assert report["matches_parsed"] == 2
    assert report["timezone_conversion"] == "not_performed"
    assert report["training_eligibility"] == "not_approved"
    observed = report["source_observation_audit"]
    assert observed["rows_read"] == 2
    assert observed["competition_match_counts"] == {"Nigeria Professional League 2024/25": 1, "Sample League 2024/25": 1}
    assert observed["kickoff_time_precision_counts"] == {"minute": 2}
    assert observed["training_eligibility"] == "not_approved"
    assert {row["source_path"] for row in rows} == {
        "world/africa/nigeria/league.txt",
        "world/europe/sample/league.txt",
    }
    saved_report = json.loads((tmp_path / "parsed.jsonl.report.json").read_text())
    assert saved_report["archive_sha256"] == report["archive_sha256"]
    assert saved_report["source_observation_audit"]["input_sha256"] == observed["input_sha256"]


def test_batch_rejects_archive_checksum_mismatch(tmp_path):
    archive, manifest = make_archive(tmp_path, {"league.txt": MATCH})
    manifest.write_text(json.dumps({
        "repository": REPOSITORY, "source_id": REPOSITORY, "commit": COMMIT,
        "archive_url": ARCHIVE_URL, "declared_repository_license": LICENSE,
        "archive_file": archive.name,
        "processing_status": "raw_archive_only_not_parsed_or_training_approved",
        "archive_sha256": "0" * 64,
    }), encoding="utf-8")
    with pytest.raises(ValueError, match="does not match"):
        process_archive(archive, manifest, tmp_path / "out.jsonl")


def test_batch_records_malformed_encoding_without_losing_valid_file(tmp_path):
    archive = tmp_path / "mixed.zip"
    with zipfile.ZipFile(archive, "w") as zf:
        zf.writestr("world/valid.txt", MATCH)
        zf.writestr("world/bad.txt", b"= League\n\xff")
    manifest = tmp_path / "mixed.zip.manifest.json"
    manifest.write_text(json.dumps({
        "repository": REPOSITORY, "source_id": REPOSITORY, "commit": COMMIT,
        "archive_url": ARCHIVE_URL, "declared_repository_license": LICENSE,
        "archive_file": archive.name,
        "processing_status": "raw_archive_only_not_parsed_or_training_approved",
        "archive_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
    }), encoding="utf-8")
    report = process_archive(archive, manifest, tmp_path / "mixed.jsonl")
    assert report["matches_parsed"] == 1
    assert len(report["decode_or_parse_errors"]) == 1


def test_batch_rejects_zip_path_traversal(tmp_path):
    archive, manifest = make_archive(tmp_path, {"../escape.txt": MATCH})
    with pytest.raises(ValueError, match="unsafe ZIP member path"):
        process_archive(archive, manifest, tmp_path / "out.jsonl")


def test_batch_refuses_overwriting_output(tmp_path):
    archive, manifest = make_archive(tmp_path, {"league.txt": MATCH})
    output = tmp_path / "existing.jsonl"
    output.write_text("keep", encoding="utf-8")
    with pytest.raises(FileExistsError):
        process_archive(archive, manifest, output)


def test_batch_rejects_unapproved_repository_or_misrepresented_license(tmp_path):
    archive, manifest = make_archive(tmp_path, {"league.txt": MATCH})
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["repository"] = "unknown/provider"
    payload["source_id"] = "unknown/provider"
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="allowlist"):
        process_archive(archive, manifest, tmp_path / "out.jsonl")

    archive, manifest = make_archive(tmp_path, {"league.txt": MATCH})
    payload = json.loads(manifest.read_text(encoding="utf-8"))
    payload["declared_repository_license"] = "MIT"
    manifest.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="licence"):
        process_archive(archive, manifest, tmp_path / "out.jsonl")


def test_batch_rejects_wrong_pinned_url_archive_name_or_processing_status(tmp_path):
    for field, value, message in (
        ("archive_url", "https://example.com/archive.zip", "archive_url"),
        ("archive_file", "other.zip", "archive_file"),
        ("processing_status", "training_approved", "processing status"),
    ):
        archive, manifest = make_archive(tmp_path, {"league.txt": MATCH})
        payload = json.loads(manifest.read_text(encoding="utf-8"))
        payload[field] = value
        manifest.write_text(json.dumps(payload), encoding="utf-8")
        with pytest.raises(ValueError, match=message):
            process_archive(archive, manifest, tmp_path / f"{field}.jsonl")

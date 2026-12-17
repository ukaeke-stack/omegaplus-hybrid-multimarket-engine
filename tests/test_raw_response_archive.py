from datetime import datetime, timezone
import json

import pytest

from omegaplus_engine.data.raw_archive import RawResponseArchive


def test_archive_stores_exact_bytes_and_verifiable_manifest(tmp_path):
    archive = RawResponseArchive(tmp_path)
    body = b'{"fixtures":[{"id":"m-1"}]}\n'
    capture = archive.store(
        "approved-demo",
        "capture-001",
        body,
        content_type="application/json",
        retrieved_at_utc=datetime(2026, 12, 17, 4, 0, tzinfo=timezone.utc),
        metadata={"http_status": 200, "endpoint_id": "fixtures-v1"},
    )
    assert capture.body_path.read_bytes() == body
    manifest = json.loads(capture.manifest_path.read_text(encoding="utf-8"))
    assert manifest["sha256"] == capture.sha256
    assert manifest["byte_length"] == len(body)
    assert manifest["retrieved_at_utc"] == "2026-12-17T04:00:00.000000Z"
    archive.verify(capture)


def test_archive_deduplicates_body_but_keeps_distinct_capture_manifests(tmp_path):
    archive = RawResponseArchive(tmp_path)
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    first = archive.store("demo", "capture-a", b"same", content_type="text/plain", retrieved_at_utc=now)
    second = archive.store("demo", "capture-b", b"same", content_type="text/plain", retrieved_at_utc=now)
    assert first.body_path == second.body_path
    assert first.manifest_path != second.manifest_path


def test_archive_rejects_capture_id_reuse_with_different_metadata(tmp_path):
    archive = RawResponseArchive(tmp_path)
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    archive.store("demo", "capture-a", b"one", content_type="text/plain", retrieved_at_utc=now)
    with pytest.raises(ValueError, match="collision"):
        archive.store("demo", "capture-a", b"two", content_type="text/plain", retrieved_at_utc=now)


@pytest.mark.parametrize("source_id,capture_id", [
    ("../escape", "capture-a"),
    ("demo", "../escape"),
    ("demo/subdir", "capture-a"),
])
def test_archive_rejects_path_traversal(tmp_path, source_id, capture_id):
    with pytest.raises(ValueError):
        RawResponseArchive(tmp_path).store(
            source_id, capture_id, b"body", content_type="text/plain",
            retrieved_at_utc=datetime(2026, 12, 17, tzinfo=timezone.utc),
        )


def test_archive_requires_timezone_aware_timestamp_and_nonempty_bytes(tmp_path):
    archive = RawResponseArchive(tmp_path)
    with pytest.raises(ValueError, match="timezone-aware"):
        archive.store("demo", "capture-a", b"body", content_type="text/plain",
                      retrieved_at_utc=datetime(2026, 12, 17))
    with pytest.raises(ValueError, match="non-empty bytes"):
        archive.store("demo", "capture-b", b"", content_type="text/plain",
                      retrieved_at_utc=datetime(2026, 12, 17, tzinfo=timezone.utc))


def test_verify_detects_body_tampering(tmp_path):
    archive = RawResponseArchive(tmp_path)
    capture = archive.store(
        "demo", "capture-a", b"original", content_type="application/octet-stream",
        retrieved_at_utc=datetime(2026, 12, 17, tzinfo=timezone.utc),
    )
    capture.body_path.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="SHA-256"):
        archive.verify(capture)

from datetime import datetime, timedelta, timezone
import hashlib
import json

import pytest

from omegaplus_engine.data.raw_archive import ImmutableSourceArtifactArchive


def test_archive_preserves_exact_bytes_and_verifies_digest(tmp_path):
    source = tmp_path / "provider-export.csv"
    payload = b"match_id,home_team,away_team\n1,A,B\n"
    source.write_bytes(payload)
    archived_at = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)

    archive = ImmutableSourceArtifactArchive(tmp_path / "archive")
    artifact = archive.archive_file(
        source, source_id="feed-a", archived_at_utc=archived_at
    )

    assert artifact.blob_path.read_bytes() == payload
    assert artifact.sha256 == hashlib.sha256(payload).hexdigest()
    assert artifact.byte_count == len(payload)
    metadata = json.loads(artifact.metadata_path.read_text(encoding="utf-8"))
    assert metadata["artifact_kind"] == "acquired_source_file"
    assert metadata["source_id"] == "feed-a"
    assert metadata["archived_at_utc"] == "2026-12-16T10:00:00.000000Z"


def test_rearchiving_same_bytes_is_idempotent_and_preserves_first_timestamp(tmp_path):
    source = tmp_path / "feed.json"
    source.write_bytes(b'{"matches":[]}')
    archive = ImmutableSourceArtifactArchive(tmp_path / "archive")
    first_time = datetime(2026, 12, 16, 10, 0, tzinfo=timezone.utc)
    second_time = first_time + timedelta(hours=1)

    first = archive.archive_file(source, source_id="feed-a", archived_at_utc=first_time)
    second = archive.archive_file(source, source_id="feed-a", archived_at_utc=second_time)

    assert first.sha256 == second.sha256
    assert first.blob_path == second.blob_path
    metadata = json.loads(second.metadata_path.read_text(encoding="utf-8"))
    assert metadata["archived_at_utc"] == "2026-12-16T10:00:00.000000Z"


def test_same_bytes_from_different_sources_are_separately_attributed(tmp_path):
    source = tmp_path / "export.csv"
    source.write_bytes(b"same bytes")
    archive = ImmutableSourceArtifactArchive(tmp_path / "archive")

    first = archive.archive_file(source, source_id="feed-a")
    second = archive.archive_file(source, source_id="feed-b")

    assert first.sha256 == second.sha256
    assert first.blob_path != second.blob_path
    assert json.loads(first.metadata_path.read_text())["source_id"] == "feed-a"
    assert json.loads(second.metadata_path.read_text())["source_id"] == "feed-b"


def test_archive_rejects_naive_timestamps_and_missing_source(tmp_path):
    source = tmp_path / "export.csv"
    source.write_bytes(b"x")
    archive = ImmutableSourceArtifactArchive(tmp_path / "archive")

    with pytest.raises(ValueError, match="timezone-aware"):
        archive.archive_file(
            source,
            source_id="feed-a",
            archived_at_utc=datetime(2026, 12, 16, 10, 0),
        )
    with pytest.raises(ValueError, match="existing regular file"):
        archive.archive_file(tmp_path / "missing.csv", source_id="feed-a")

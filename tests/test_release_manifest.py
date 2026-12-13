from datetime import date, datetime, timezone
import hashlib
import json

import pytest

from omegaplus_engine.data.release_manifest import (
    DatasetReleaseManifest,
    read_manifest,
    serialize_manifest,
    sha256_file,
    write_manifest,
)


def sample(**overrides):
    values = {
        "source_id": "demo-source",
        "source_release": "2026-12-release-1",
        "retrieved_at_utc": datetime(2026, 12, 13, 12, tzinfo=timezone.utc),
        "source_url": "https://example.org/releases/data.csv",
        "raw_sha256": "a" * 64,
        "raw_file_size_bytes": 1234,
        "record_count": 25,
        "date_range_start": date(2025, 1, 1),
        "date_range_end": date(2026, 12, 1),
        "competitions": ("league-a", "league-b"),
        "seasons": ("2025", "2026"),
        "retrieval_method": "manual_download",
        "normalization_version": "canonical-v2",
        "attribution_snapshot": "Credit the publisher as stated in the release terms.",
        "license_evidence": ("https://example.org/licence",),
        "row_level_license_notes": ("Rows with separate licences are preserved.",),
    }
    values.update(overrides)
    return DatasetReleaseManifest(**values)


def test_manifest_round_trip_is_deterministic(tmp_path):
    manifest = sample()
    path = tmp_path / "manifest.json"
    write_manifest(manifest, path)
    loaded = read_manifest(path)
    assert loaded == manifest
    assert serialize_manifest(loaded) == path.read_text(encoding="utf-8")


def test_manifest_writer_refuses_overwrite(tmp_path):
    path = tmp_path / "manifest.json"
    write_manifest(sample(), path)
    with pytest.raises(FileExistsError):
        write_manifest(sample(source_release="changed"), path)


def test_manifest_rejects_invalid_checksum():
    with pytest.raises(ValueError, match="64 lowercase hexadecimal"):
        sample(raw_sha256="not-a-checksum")


@pytest.mark.parametrize("field,value", [
    ("raw_file_size_bytes", True),
    ("raw_file_size_bytes", 0),
    ("record_count", -1),
    ("record_count", True),
])
def test_manifest_rejects_invalid_counts(field, value):
    with pytest.raises(ValueError):
        sample(**{field: value})


def test_manifest_requires_timezone_aware_retrieval_time():
    with pytest.raises(ValueError, match="timezone-aware"):
        sample(retrieved_at_utc=datetime(2026, 12, 13, 12))


def test_manifest_rejects_reversed_date_range():
    with pytest.raises(ValueError, match="cannot be after"):
        sample(date_range_start=date(2026, 1, 1), date_range_end=date(2025, 1, 1))


def test_manifest_rejects_datetime_where_date_is_required():
    with pytest.raises(ValueError, match="must be a date"):
        sample(date_range_start=datetime(2025, 1, 1, tzinfo=timezone.utc))


def test_manifest_rejects_duplicate_coverage_values():
    with pytest.raises(ValueError, match="must not contain duplicates"):
        sample(competitions=("league-a", "league-a"))


def test_manifest_rejects_non_http_source_url():
    with pytest.raises(ValueError, match="absolute HTTP"):
        sample(source_url="file:///tmp/data.csv")


def test_reader_rejects_unknown_fields(tmp_path):
    path = tmp_path / "bad.json"
    payload = json.loads(serialize_manifest(sample()))
    payload["guessed_coverage"] = True
    path.write_text(json.dumps(payload), encoding="utf-8")
    with pytest.raises(ValueError, match="fields mismatch"):
        read_manifest(path)


def test_sha256_file_streams_exact_raw_bytes(tmp_path):
    path = tmp_path / "raw.csv"
    path.write_bytes(b"match_id,score\nm1,2-1\n")
    assert sha256_file(path) == hashlib.sha256(path.read_bytes()).hexdigest()


def test_release_key_is_source_and_release_pair():
    assert sample().release_key == ("demo-source", "2026-12-release-1")

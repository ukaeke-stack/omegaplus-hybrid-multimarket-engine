from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from unittest.mock import patch

import pytest

from omegaplus_engine.data.free_sources import (
    acquire_archive,
    build_archive_url,
    sha256_bytes,
)

COMMIT = "a" * 40


def make_zip_bytes(*, corrupt: bool = False) -> bytes:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("world/2025/league.txt", b"2025-01-01,Home,Away,2,1\\n")
    payload = output.getvalue()
    if corrupt:
        # Corrupt the central-directory CRC so ZipFile.testzip() must reject
        # the member deterministically, independent of compression details.
        damaged = bytearray(payload)
        central_directory_offset = damaged.find(b"PK\\x01\\x02")
        if central_directory_offset < 0:
            raise AssertionError("test ZIP has no central-directory entry")
        damaged[central_directory_offset + 16] ^= 0x01
        return bytes(damaged)
    return payload


ZIP_BYTES = make_zip_bytes()


def test_build_archive_url_requires_allowlisted_repo_and_full_sha():
    assert build_archive_url("openfootball/world", COMMIT).endswith(f"/{COMMIT}")
    with pytest.raises(ValueError):
        build_archive_url("someone/unknown", COMMIT)
    with pytest.raises(ValueError):
        build_archive_url("openfootball/world", "main")


def test_acquire_archive_writes_immutable_archive_and_manifest(tmp_path: Path):
    response = io.BytesIO(ZIP_BYTES)
    response.headers = {"Content-Length": str(len(ZIP_BYTES))}  # type: ignore[attr-defined]
    with patch("omegaplus_engine.data.free_sources.urllib.request.urlopen", return_value=response):
        result = acquire_archive("openfootball/world", COMMIT, tmp_path / "world.zip")

    archive = tmp_path / "world.zip"
    manifest = tmp_path / "world.zip.manifest.json"
    assert archive.read_bytes() == ZIP_BYTES
    assert result["archive_sha256"] == sha256_bytes(ZIP_BYTES)
    assert json.loads(manifest.read_text())["commit"] == COMMIT
    assert json.loads(manifest.read_text())["processing_status"] == "raw_archive_only_not_parsed_or_training_approved"


def test_acquire_archive_refuses_overwrite(tmp_path: Path):
    target = tmp_path / "world.zip"
    target.write_bytes(b"existing")
    with pytest.raises(FileExistsError):
        acquire_archive("openfootball/world", COMMIT, target)


def test_acquire_archive_rejects_non_zip_payload(tmp_path: Path):
    response = io.BytesIO(b"not a zip")
    response.headers = {"Content-Length": "9"}  # type: ignore[attr-defined]
    with patch("omegaplus_engine.data.free_sources.urllib.request.urlopen", return_value=response):
        with pytest.raises(ValueError, match="ZIP archive"):
            acquire_archive("openfootball/world", COMMIT, tmp_path / "world.zip")


def test_acquire_archive_rejects_truncated_zip(tmp_path: Path):
    payload = make_zip_bytes(corrupt=True)
    response = io.BytesIO(payload)
    response.headers = {"Content-Length": str(len(payload))}  # type: ignore[attr-defined]
    with patch("omegaplus_engine.data.free_sources.urllib.request.urlopen", return_value=response):
        with pytest.raises(ValueError, match="corrupt member"):
            acquire_archive("openfootball/world", COMMIT, tmp_path / "world.zip")


def test_acquire_archive_refuses_existing_manifest_before_download(tmp_path: Path):
    target = tmp_path / "world.zip"
    target.with_suffix(".zip.manifest.json").write_text("existing", encoding="utf-8")
    with pytest.raises(FileExistsError, match="manifest already exists"):
        acquire_archive("openfootball/world", COMMIT, target)


def test_acquire_archive_enforces_size_limit(tmp_path: Path):
    response = io.BytesIO(ZIP_BYTES)
    response.headers = {"Content-Length": str(len(ZIP_BYTES))}  # type: ignore[attr-defined]
    with patch("omegaplus_engine.data.free_sources.urllib.request.urlopen", return_value=response):
        with pytest.raises(ValueError, match="maximum size"):
            acquire_archive("openfootball/world", COMMIT, tmp_path / "world.zip", max_bytes=4)

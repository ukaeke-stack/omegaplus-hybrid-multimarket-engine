import hashlib
import io
import json
import zipfile

import pytest

from omegaplus_engine.data import wfd_acquire


def _zip_bytes(member="data/matches.csv", content=b"a,b\\n1,2\\n"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(member, content)
    return buffer.getvalue()


class _Response(io.BytesIO):
    headers = {"Content-Length": "1024"}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_acquire_pinned_release_checks_digest_and_writes_provenance(tmp_path, monkeypatch):
    payload = _zip_bytes()
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(wfd_acquire, "EXPECTED_ARCHIVE_SHA256", digest)
    monkeypatch.setattr(wfd_acquire.urllib.request, "urlopen", lambda *a, **k: _Response(payload))
    output = tmp_path / "wfd.zip"
    result = wfd_acquire.acquire_wfd_release(output)
    manifest = json.loads((tmp_path / "wfd.zip.manifest.json").read_text())
    assert output.read_bytes() == payload
    assert result["archive_sha256"] == digest
    assert result["revision"] == wfd_acquire.REVISION
    assert manifest["dataset_license"] == "CC BY 4.0"
    assert manifest["required_attribution"] == wfd_acquire.ATTRIBUTION
    assert "data/matches.csv" in manifest["archive_members"]
    assert result["processing_status"].startswith("raw_archive_only")


def test_acquire_rejects_checksum_mismatch_without_writing(tmp_path, monkeypatch):
    payload = _zip_bytes()
    monkeypatch.setattr(wfd_acquire, "EXPECTED_ARCHIVE_SHA256", "0" * 64)
    monkeypatch.setattr(wfd_acquire.urllib.request, "urlopen", lambda *a, **k: _Response(payload))
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        wfd_acquire.acquire_wfd_release(tmp_path / "wfd.zip")
    assert not (tmp_path / "wfd.zip").exists()


def test_acquire_rejects_archive_without_expected_csv(tmp_path, monkeypatch):
    payload = _zip_bytes("unexpected.csv")
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(wfd_acquire, "EXPECTED_ARCHIVE_SHA256", digest)
    monkeypatch.setattr(wfd_acquire.urllib.request, "urlopen", lambda *a, **k: _Response(payload))
    with pytest.raises(ValueError, match="does not contain data/matches.csv"):
        wfd_acquire.acquire_wfd_release(tmp_path / "wfd.zip")


def test_acquire_rejects_path_traversal(tmp_path, monkeypatch):
    payload = _zip_bytes("../data/matches.csv")
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(wfd_acquire, "EXPECTED_ARCHIVE_SHA256", digest)
    monkeypatch.setattr(wfd_acquire.urllib.request, "urlopen", lambda *a, **k: _Response(payload))
    with pytest.raises(ValueError, match="unsafe"):
        wfd_acquire.acquire_wfd_release(tmp_path / "wfd.zip")


def test_acquire_refuses_overwrite(tmp_path):
    output = tmp_path / "wfd.zip"
    output.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        wfd_acquire.acquire_wfd_release(output)
    assert output.read_bytes() == b"keep"


def test_acquire_rejects_duplicate_archive_member_names(tmp_path, monkeypatch):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data/matches.csv", b"first")
        archive.writestr("data/matches.csv", b"second")
    payload = buffer.getvalue()
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(wfd_acquire, "EXPECTED_ARCHIVE_SHA256", digest)
    monkeypatch.setattr(wfd_acquire.urllib.request, "urlopen", lambda *a, **k: _Response(payload))
    with pytest.raises(ValueError, match="duplicate WFD archive member"):
        wfd_acquire.acquire_wfd_release(tmp_path / "wfd.zip")


def test_acquire_rejects_windows_drive_member_paths(tmp_path, monkeypatch):
    payload = _zip_bytes("C:/data/matches.csv")
    digest = hashlib.sha256(payload).hexdigest()
    monkeypatch.setattr(wfd_acquire, "EXPECTED_ARCHIVE_SHA256", digest)
    monkeypatch.setattr(wfd_acquire.urllib.request, "urlopen", lambda *a, **k: _Response(payload))
    with pytest.raises(ValueError, match="unsafe"):
        wfd_acquire.acquire_wfd_release(tmp_path / "wfd.zip")

import hashlib
from datetime import datetime, timedelta, timezone

import pytest

from omegaplus_engine.data.result_availability_evidence import ResultAvailabilityEvidence
from omegaplus_engine.data.result_availability_artifacts import (
    verify_raw_evidence_bytes,
    verify_raw_evidence_file,
)

CONTENT = b'{"match":"match-1","score":"2-1","published_at":"2025-01-01T12:00:00Z"}'
UTC = timezone.utc
OBSERVED = datetime(2025, 1, 1, 12, tzinfo=UTC)


def evidence(content=CONTENT):
    return ResultAvailabilityEvidence(
        evidence_id="ev-1",
        match_id="match-1",
        source_name="Official match centre",
        canonical_url="https://example.org/matches/1",
        observed_at_utc=OBSERVED,
        timestamp_kind="exact_publication",
        retrieved_at_utc=OBSERVED + timedelta(minutes=5),
        raw_evidence_ref="artifact://evidence/ev-1.json",
        raw_sha256=hashlib.sha256(content).hexdigest(),
        parser_version="parser-1",
        licence_basis="review required",
    )


def test_raw_bytes_are_verified_against_evidence_digest():
    item = evidence()
    assert verify_raw_evidence_bytes(item, CONTENT) == item.raw_sha256


def test_raw_bytes_with_wrong_digest_are_rejected():
    item = evidence()
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_raw_evidence_bytes(item, CONTENT + b"tampered")


@pytest.mark.parametrize("content", [b"", "not-bytes", None])
def test_raw_bytes_must_be_non_empty_bytes(content):
    with pytest.raises(ValueError, match="non-empty bytes"):
        verify_raw_evidence_bytes(evidence(), content)


def test_raw_artifact_file_verifies_streaming_digest_and_size(tmp_path):
    item = evidence()
    path = tmp_path / "raw.json"
    path.write_bytes(CONTENT)
    assert verify_raw_evidence_file(item, path, chunk_size=7) == {
        "sha256": item.raw_sha256,
        "bytes": len(CONTENT),
    }


def test_raw_artifact_file_rejects_tampering(tmp_path):
    path = tmp_path / "raw.json"
    path.write_bytes(CONTENT + b"tampered")
    with pytest.raises(ValueError, match="SHA-256 mismatch"):
        verify_raw_evidence_file(evidence(), path)


def test_raw_artifact_file_rejects_empty_and_oversized_files(tmp_path):
    empty = tmp_path / "empty"
    empty.write_bytes(b"")
    with pytest.raises(ValueError, match="non-empty"):
        verify_raw_evidence_file(evidence(), empty)

    large = tmp_path / "large"
    large.write_bytes(CONTENT)
    with pytest.raises(ValueError, match="exceeds max_bytes"):
        verify_raw_evidence_file(evidence(), large, max_bytes=len(CONTENT) - 1)


def test_raw_artifact_file_rejects_symlinks(tmp_path):
    target = tmp_path / "target"
    target.write_bytes(CONTENT)
    link = tmp_path / "link"
    try:
        link.symlink_to(target)
    except (NotImplementedError, OSError):
        pytest.skip("symlinks are not supported on this platform")
    with pytest.raises(ValueError, match="regular non-symlink"):
        verify_raw_evidence_file(evidence(), link)


def test_raw_artifact_file_rejects_non_evidence_and_invalid_limits(tmp_path):
    path = tmp_path / "raw.json"
    path.write_bytes(CONTENT)
    with pytest.raises(ValueError, match="ResultAvailabilityEvidence"):
        verify_raw_evidence_file(object(), path)
    with pytest.raises(ValueError, match="max_bytes"):
        verify_raw_evidence_file(evidence(), path, max_bytes=True)
    with pytest.raises(ValueError, match="chunk_size"):
        verify_raw_evidence_file(evidence(), path, chunk_size=0)

def test_raw_artifact_file_rejects_directories(tmp_path):
    directory = tmp_path / "directory"
    directory.mkdir()
    with pytest.raises(ValueError, match="regular non-symlink"):
        verify_raw_evidence_file(evidence(), directory)

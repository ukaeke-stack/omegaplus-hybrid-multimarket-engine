"""Verification helpers for preserved raw result-availability evidence artifacts.

These helpers verify byte integrity against the SHA-256 recorded in an evidence
metadata record. They do not prove source authenticity, timestamp semantics,
licensing, or adjudication correctness.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from pathlib import Path
import stat

from omegaplus_engine.data.result_availability_evidence import ResultAvailabilityEvidence


DEFAULT_MAX_ARTIFACT_BYTES = 100 * 1024 * 1024


def verify_raw_evidence_bytes(
    evidence: ResultAvailabilityEvidence,
    content: bytes,
) -> str:
    """Verify supplied raw bytes against an evidence record; return SHA-256."""
    if not isinstance(evidence, ResultAvailabilityEvidence):
        raise ValueError("evidence must be a ResultAvailabilityEvidence")
    if not isinstance(content, bytes) or not content:
        raise ValueError("raw evidence content must be non-empty bytes")
    digest = hashlib.sha256(content).hexdigest()
    if not hmac.compare_digest(digest, evidence.raw_sha256):
        raise ValueError(
            f"raw evidence SHA-256 mismatch for evidence_id {evidence.evidence_id!r}"
        )
    return digest


def verify_raw_evidence_file(
    evidence: ResultAvailabilityEvidence,
    path: str | Path,
    *,
    max_bytes: int = DEFAULT_MAX_ARTIFACT_BYTES,
    chunk_size: int = 1024 * 1024,
) -> dict[str, int | str]:
    """Verify a regular, non-symlink artifact file without loading it all at once."""
    if not isinstance(evidence, ResultAvailabilityEvidence):
        raise ValueError("evidence must be a ResultAvailabilityEvidence")
    if isinstance(max_bytes, bool) or not isinstance(max_bytes, int) or max_bytes <= 0:
        raise ValueError("max_bytes must be a positive integer")
    if isinstance(chunk_size, bool) or not isinstance(chunk_size, int) or chunk_size <= 0:
        raise ValueError("chunk_size must be a positive integer")
    artifact = Path(path)
    nofollow = getattr(os, "O_NOFOLLOW", None)
    if nofollow is None:
        raise ValueError("platform does not support race-safe no-follow artifact opening")
    flags = os.O_RDONLY | nofollow | getattr(os, "O_CLOEXEC", 0)
    try:
        descriptor = os.open(artifact, flags)
    except OSError as exc:
        raise ValueError("raw evidence artifact cannot be opened safely; a regular non-symlink file is required") from exc

    digest = hashlib.sha256()
    bytes_read = 0
    try:
        metadata = os.fstat(descriptor)
        if not stat.S_ISREG(metadata.st_mode):
            raise ValueError("raw evidence artifact must be a regular non-symlink file")
        if metadata.st_size <= 0:
            raise ValueError("raw evidence artifact must be non-empty")
        if metadata.st_size > max_bytes:
            raise ValueError("raw evidence artifact exceeds max_bytes")
        with os.fdopen(descriptor, "rb") as stream:
            descriptor = -1  # fdopen now owns the descriptor
            while True:
                block = stream.read(chunk_size)
                if not block:
                    break
                bytes_read += len(block)
                if bytes_read > max_bytes:
                    raise ValueError("raw evidence artifact exceeds max_bytes")
                digest.update(block)
            final_metadata = os.fstat(stream.fileno())
            if (
                final_metadata.st_dev != metadata.st_dev
                or final_metadata.st_ino != metadata.st_ino
                or bytes_read != metadata.st_size
            ):
                raise ValueError("raw evidence artifact changed while being verified")
    except OSError as exc:
        raise ValueError("raw evidence artifact could not be read") from exc
    finally:
        if descriptor >= 0:
            os.close(descriptor)

    actual = digest.hexdigest()
    if bytes_read != metadata.st_size:
        raise ValueError("raw evidence artifact changed while being verified")
    if not hmac.compare_digest(actual, evidence.raw_sha256):
        raise ValueError(
            f"raw evidence SHA-256 mismatch for evidence_id {evidence.evidence_id!r}"
        )
    return {"sha256": actual, "bytes": bytes_read}

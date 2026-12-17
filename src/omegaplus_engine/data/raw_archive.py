"""Immutable, content-addressed storage for provider response bytes.

This module stores response bodies exactly as received. It does not perform
network requests, interpret provider terms, or authorize data use.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any

_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")


def _safe_id(value: str, field: str) -> str:
    if not isinstance(value, str) or not _SAFE_ID.fullmatch(value):
        raise ValueError(f"{field} must be a safe 1-128 character identifier")
    if value in {".", ".."}:
        raise ValueError(f"{field} is invalid")
    return value


def _utc_stamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("retrieved_at_utc must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _publish_immutable(path: Path, payload: bytes) -> None:
    """Atomically publish a new file without ever replacing an existing one."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temp_name = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".pending-", delete=False) as handle:
            temp_name = handle.name
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        try:
            os.link(temp_name, path)
        except FileExistsError:
            existing = path.read_bytes()
            if existing != payload:
                raise ValueError(f"immutable archive collision at {path}")
        finally:
            os.unlink(temp_name)
    except Exception:
        if temp_name and os.path.exists(temp_name):
            os.unlink(temp_name)
        raise


@dataclass(frozen=True, slots=True)
class RawResponseCapture:
    source_id: str
    capture_id: str
    sha256: str
    byte_length: int
    content_type: str
    retrieved_at_utc: str
    body_path: Path
    manifest_path: Path


class RawResponseArchive:
    """Persist raw response bodies and append-only capture manifests.

    Bodies are deduplicated by SHA-256 within a source. Capture manifests are
    immutable and keyed by caller-supplied capture IDs. Do not put credentials,
    authorization headers, signed URLs, or personal data in metadata.
    """

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def store(
        self,
        source_id: str,
        capture_id: str,
        body: bytes,
        *,
        content_type: str,
        retrieved_at_utc: datetime,
        metadata: dict[str, Any] | None = None,
    ) -> RawResponseCapture:
        source = _safe_id(source_id, "source_id")
        capture = _safe_id(capture_id, "capture_id")
        if not isinstance(body, bytes) or not body:
            raise ValueError("body must be non-empty bytes")
        if not isinstance(content_type, str) or not content_type.strip():
            raise ValueError("content_type must be non-empty")
        if metadata is not None and not isinstance(metadata, dict):
            raise ValueError("metadata must be a JSON object")
        # Ensure metadata is serializable before any archive writes.
        safe_metadata = metadata or {}
        try:
            encoded_metadata = json.dumps(safe_metadata, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("metadata must contain JSON-serializable values") from exc
        digest = hashlib.sha256(body).hexdigest()
        retrieved = _utc_stamp(retrieved_at_utc)
        body_path = self.root / source / "blobs" / digest[:2] / f"{digest}.body"
        manifest_path = self.root / source / "captures" / f"{capture}.json"
        _publish_immutable(body_path, body)
        manifest = {
            "manifest_version": 1,
            "source_id": source,
            "capture_id": capture,
            "sha256": digest,
            "byte_length": len(body),
            "content_type": content_type.strip(),
            "retrieved_at_utc": retrieved,
            "metadata": json.loads(encoded_metadata),
        }
        manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode("utf-8")
        _publish_immutable(manifest_path, manifest_bytes)
        return RawResponseCapture(
            source_id=source,
            capture_id=capture,
            sha256=digest,
            byte_length=len(body),
            content_type=content_type.strip(),
            retrieved_at_utc=retrieved,
            body_path=body_path,
            manifest_path=manifest_path,
        )

    @staticmethod
    def verify(capture: RawResponseCapture) -> None:
        """Verify the stored body against the capture manifest and its digest."""
        body = capture.body_path.read_bytes()
        manifest = json.loads(capture.manifest_path.read_text(encoding="utf-8"))
        digest = hashlib.sha256(body).hexdigest()
        if digest != capture.sha256 or digest != manifest.get("sha256"):
            raise ValueError("raw response SHA-256 verification failed")
        if len(body) != capture.byte_length or len(body) != manifest.get("byte_length"):
            raise ValueError("raw response byte length verification failed")
        if manifest.get("source_id") != capture.source_id or manifest.get("capture_id") != capture.capture_id:
            raise ValueError("raw response capture identity verification failed")

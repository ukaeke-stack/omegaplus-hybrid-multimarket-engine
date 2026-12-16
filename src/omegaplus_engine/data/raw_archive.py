"""Content-addressed immutable archive for acquired source-file bytes."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import mimetypes
import os
from pathlib import Path


@dataclass(frozen=True, slots=True)
class ArchivedSourceArtifact:
    source_id: str
    sha256: str
    byte_count: int
    blob_path: Path
    metadata_path: Path
    media_type: str


def _utc_stamp(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("archived_at_utc must be timezone-aware")
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def _write_exclusive(path: Path, payload: bytes) -> None:
    """Create a file once; if it exists, require byte-for-byte identity."""
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o444)
    except FileExistsError:
        if path.read_bytes() != payload:
            raise ValueError(f"content-addressed archive collision: {path.name}")
        return
    try:
        with os.fdopen(descriptor, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    except Exception:
        path.unlink(missing_ok=True)
        raise
    try:
        path.chmod(0o444)
    except OSError:
        pass


class ImmutableSourceArtifactArchive:
    """Archive exact input-file bytes; this is not an HTTP response recorder."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)

    def archive_file(
        self,
        source_path: str | Path,
        *,
        source_id: str,
        archived_at_utc: datetime | None = None,
        media_type: str | None = None,
    ) -> ArchivedSourceArtifact:
        if not isinstance(source_id, str) or not source_id.strip():
            raise ValueError("source_id must be a non-empty string")
        source = Path(source_path)
        if not source.is_file():
            raise ValueError("source artifact must be an existing regular file")
        payload = source.read_bytes()
        digest = hashlib.sha256(payload).hexdigest()
        source_key = hashlib.sha256(source_id.strip().encode("utf-8")).hexdigest()
        detected_type = media_type or mimetypes.guess_type(source.name)[0] or "application/octet-stream"
        if not isinstance(detected_type, str) or not detected_type.strip():
            raise ValueError("media_type must be a non-empty string")

        directory = self.root / source_key
        directory.mkdir(parents=True, exist_ok=True)
        blob_path = directory / f"{digest}.blob"
        metadata_path = directory / f"{digest}.json"
        metadata = {
            "archive_version": 1,
            "artifact_kind": "acquired_source_file",
            "source_id": source_id.strip(),
            "original_filename": source.name,
            "sha256": digest,
            "byte_count": len(payload),
            "media_type": detected_type,
            "archived_at_utc": _utc_stamp(archived_at_utc or datetime.now(timezone.utc)),
        }
        encoded = (json.dumps(metadata, sort_keys=True, indent=2) + "\n").encode("utf-8")
        _write_exclusive(blob_path, payload)
        try:
            _write_exclusive(metadata_path, encoded)
        except ValueError:
            # Re-archiving identical bytes preserves the original archive time.
            existing = json.loads(metadata_path.read_text(encoding="utf-8"))
            stable_keys = (
                "archive_version", "artifact_kind", "source_id",
                "original_filename", "sha256", "byte_count", "media_type",
            )
            if any(existing.get(key) != metadata.get(key) for key in stable_keys):
                raise
        if hashlib.sha256(blob_path.read_bytes()).hexdigest() != digest:
            raise ValueError("archived source artifact failed SHA-256 verification")
        return ArchivedSourceArtifact(
            source_id.strip(), digest, len(payload), blob_path, metadata_path, detected_type
        )

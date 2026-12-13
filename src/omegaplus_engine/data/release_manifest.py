"""Immutable, deterministic release-level provenance manifests.

A manifest records observed properties of one downloaded source artifact. It
does not establish that source claims, licensing, timestamps, or coverage are
true; those require independently retained evidence and review.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse

_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _required_text(value: str, field: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")


def _http_url(value: str, field: str) -> None:
    _required_text(value, field)
    parsed = urlparse(value)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"{field} must be an absolute HTTP(S) URL")


def _aware_utc(value: datetime, field: str) -> datetime:
    if not isinstance(value, datetime) or value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field} must be a timezone-aware datetime")
    return value.astimezone(timezone.utc)


def _date(value: date, field: str) -> None:
    if type(value) is not date:
        raise ValueError(f"{field} must be a date (not a datetime)")


def _unique_texts(values: tuple[str, ...], field: str) -> None:
    if not isinstance(values, tuple):
        raise ValueError(f"{field} must be a tuple of strings")
    for value in values:
        _required_text(value, field)
    if len(values) != len(set(values)):
        raise ValueError(f"{field} must not contain duplicates")


@dataclass(frozen=True, slots=True)
class DatasetReleaseManifest:
    """Provenance for exactly one immutable raw source artifact."""

    source_id: str
    source_release: str
    retrieved_at_utc: datetime
    source_url: str
    raw_sha256: str
    raw_file_size_bytes: int
    record_count: int
    date_range_start: date
    date_range_end: date
    competitions: tuple[str, ...]
    seasons: tuple[str, ...]
    retrieval_method: str
    normalization_version: str
    attribution_snapshot: str
    license_evidence: tuple[str, ...] = ()
    row_level_license_notes: tuple[str, ...] = ()
    manifest_schema_version: str = "1.0"

    def __post_init__(self) -> None:
        for field in ("source_id", "source_release", "retrieval_method",
                      "normalization_version", "attribution_snapshot",
                      "manifest_schema_version"):
            _required_text(getattr(self, field), field)
        _http_url(self.source_url, "source_url")
        if not isinstance(self.raw_sha256, str) or not _SHA256.fullmatch(self.raw_sha256):
            raise ValueError("raw_sha256 must be 64 lowercase hexadecimal characters")
        if type(self.raw_file_size_bytes) is not int or self.raw_file_size_bytes <= 0:
            raise ValueError("raw_file_size_bytes must be a positive integer")
        if type(self.record_count) is not int or self.record_count < 0:
            raise ValueError("record_count must be a non-negative integer")
        _date(self.date_range_start, "date_range_start")
        _date(self.date_range_end, "date_range_end")
        if self.date_range_start > self.date_range_end:
            raise ValueError("date_range_start cannot be after date_range_end")
        _aware_utc(self.retrieved_at_utc, "retrieved_at_utc")
        _unique_texts(self.competitions, "competitions")
        _unique_texts(self.seasons, "seasons")
        _unique_texts(self.license_evidence, "license_evidence")
        _unique_texts(self.row_level_license_notes, "row_level_license_notes")

    @property
    def release_key(self) -> tuple[str, str]:
        return self.source_id, self.source_release


def sha256_file(path: str | Path) -> str:
    """Calculate SHA-256 without loading the complete raw artifact into memory."""
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def manifest_dict(manifest: DatasetReleaseManifest) -> dict[str, Any]:
    """Return normalized JSON-compatible values for deterministic serialization."""
    values = asdict(manifest)
    values["retrieved_at_utc"] = _aware_utc(
        manifest.retrieved_at_utc, "retrieved_at_utc"
    ).isoformat().replace("+00:00", "Z")
    values["date_range_start"] = manifest.date_range_start.isoformat()
    values["date_range_end"] = manifest.date_range_end.isoformat()
    for field in ("competitions", "seasons", "license_evidence", "row_level_license_notes"):
        values[field] = list(values[field])
    return values


def serialize_manifest(manifest: DatasetReleaseManifest) -> str:
    """Serialize with stable key ordering and a trailing newline."""
    return json.dumps(
        manifest_dict(manifest), ensure_ascii=False, sort_keys=True, indent=2
    ) + "\n"


def write_manifest(manifest: DatasetReleaseManifest, path: str | Path) -> Path:
    """Create a manifest once; refuse overwrite to preserve append-only evidence."""
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    payload = serialize_manifest(manifest)
    with destination.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(payload)
    return destination


def read_manifest(path: str | Path) -> DatasetReleaseManifest:
    """Read a manifest and reject unknown or missing fields."""
    payload = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("manifest must be a JSON object")
    expected = set(DatasetReleaseManifest.__dataclass_fields__)
    if set(payload) != expected:
        missing = sorted(expected - set(payload))
        extra = sorted(set(payload) - expected)
        raise ValueError(f"manifest fields mismatch; missing={missing}, extra={extra}")
    try:
        retrieved = datetime.fromisoformat(payload["retrieved_at_utc"].replace("Z", "+00:00"))
        payload["retrieved_at_utc"] = retrieved
        payload["date_range_start"] = date.fromisoformat(payload["date_range_start"])
        payload["date_range_end"] = date.fromisoformat(payload["date_range_end"])
        for field in ("competitions", "seasons", "license_evidence", "row_level_license_notes"):
            payload[field] = tuple(payload[field])
        manifest = DatasetReleaseManifest(**payload)
    except (TypeError, ValueError, AttributeError) as exc:
        raise ValueError(f"invalid dataset release manifest: {exc}") from exc
    return manifest

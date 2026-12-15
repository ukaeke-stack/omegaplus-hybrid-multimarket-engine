"""Reproducible acquisition of explicitly pinned public football-data releases.

This module downloads source archives only; it does not parse, normalize, or
approve their contents for training. A full immutable commit SHA is mandatory.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import sys
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError

ALLOWED_REPOSITORIES = {
    "openfootball/world": "CC0-1.0",
    "openfootball/england": "CC0-1.0",
    "openfootball/europe": "CC0-1.0",
    "openfootball/football.json": "CC0-1.0",
    "openfootball/worldcup": "CC0-1.0",
    "openfootball/worldcup.json": "CC0-1.0",
    "openfootball/leagues": "CC0-1.0",
}
FULL_COMMIT = re.compile(r"^[0-9a-f]{40}$")
USER_AGENT = "OMEGAPLUS-free-dataset-acquirer/1.0"
DEFAULT_MAX_BYTES = 250 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 500 * 1024 * 1024
MAX_COMPRESSION_RATIO = 200


def sha256_bytes(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def build_archive_url(repository: str, commit: str) -> str:
    """Build a codeload URL only for allowlisted repos and immutable commit IDs."""
    if repository not in ALLOWED_REPOSITORIES:
        raise ValueError(f"repository is not allowlisted: {repository}")
    if not FULL_COMMIT.fullmatch(commit):
        raise ValueError("commit must be a full 40-character lowercase Git commit SHA")
    owner, name = repository.split("/", 1)
    return f"https://codeload.github.com/{owner}/{name}/zip/{commit}"


def validate_zip_archive(payload: bytes) -> None:
    """Reject truncated, corrupt, empty, or suspiciously expansive ZIP archives."""
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            entries = [item for item in archive.infolist() if not item.is_dir()]
            if not entries:
                raise ValueError("source ZIP archive contains no files")
            expanded_bytes = sum(item.file_size for item in entries)
            if expanded_bytes > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("source ZIP archive exceeds the uncompressed size limit")
            for item in entries:
                if item.file_size and item.compress_size == 0:
                    raise ValueError("source ZIP archive contains an invalid compression ratio")
                if item.compress_size and item.file_size / item.compress_size > MAX_COMPRESSION_RATIO:
                    raise ValueError("source ZIP archive exceeds the compression-ratio limit")
            corrupt_member = archive.testzip()
            if corrupt_member is not None:
                raise ValueError(f"source ZIP archive has a corrupt member: {corrupt_member}")
    except zipfile.BadZipFile as exc:
        raise ValueError("download is not a valid ZIP archive") from exc


def acquire_archive(
    repository: str,
    commit: str,
    destination: str | Path,
    *,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout: float = 30.0,
) -> dict[str, object]:
    """Download a pinned GitHub source ZIP and write a checksum/provenance sidecar."""
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    url = build_archive_url(repository, commit)
    target = Path(destination)
    sidecar = target.with_suffix(target.suffix + ".manifest.json")
    if target.exists():
        raise FileExistsError(f"destination already exists; refusing to overwrite: {target}")
    if sidecar.exists():
        raise FileExistsError(f"manifest already exists; refusing to overwrite: {sidecar}")
    target.parent.mkdir(parents=True, exist_ok=True)

    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            declared = response.headers.get("Content-Length")
            if declared and int(declared) > max_bytes:
                raise ValueError("source archive exceeds configured maximum size")
            payload = response.read(max_bytes + 1)
    except URLError as exc:
        raise OSError(f"source download failed: {exc}") from exc
    if len(payload) > max_bytes:
        raise ValueError("source archive exceeds configured maximum size")
    if not payload.startswith(b"PK\x03\x04"):
        raise ValueError("download did not return a ZIP archive")
    validate_zip_archive(payload)

    digest = sha256_bytes(payload)
    metadata: dict[str, object] = {
        "manifest_version": 1,
        "repository": repository,
        "commit": commit,
        "archive_url": url,
        "declared_repository_license": ALLOWED_REPOSITORIES[repository],
        "archive_file": target.name,
        "archive_bytes": len(payload),
        "archive_sha256": digest,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "processing_status": "raw_archive_only_not_parsed_or_training_approved",
    }

    # Exclusive creation prevents accidental replacement of a prior raw release.
    with target.open("xb") as handle:
        handle.write(payload)
    try:
        with sidecar.open("x", encoding="utf-8") as handle:
            json.dump(metadata, handle, indent=2, sort_keys=True)
            handle.write("\n")
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return metadata


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-acquire-free-source",
        description="Download an immutable, allowlisted public football-data source archive.",
    )
    parser.add_argument("--repository", required=True, choices=sorted(ALLOWED_REPOSITORIES))
    parser.add_argument("--commit", required=True, help="Full 40-character commit SHA; branches/tags are rejected")
    parser.add_argument("--output", required=True, help="Destination ZIP path")
    parser.add_argument("--max-mb", type=int, default=250)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        metadata = acquire_archive(
            args.repository,
            args.commit,
            args.output,
            max_bytes=args.max_mb * 1024 * 1024,
        )
    except (OSError, ValueError) as exc:
        print(f"Acquisition failed: {exc}", file=sys.stderr)
        return 2
    print(f"Acquired {metadata['repository']} at {metadata['commit']}")
    print(f"SHA-256: {metadata['archive_sha256']}")
    print(f"Manifest: {args.output}.manifest.json")
    print("Raw archive only; parsing and licence approval remain separate steps.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

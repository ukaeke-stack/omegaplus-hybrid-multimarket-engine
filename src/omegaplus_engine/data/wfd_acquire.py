"""Acquire the pinned WFD v1.0.0 release from Hugging Face.

The archive revision and SHA-256 are fixed from the published release record.
The raw ZIP is retained; no extraction or training approval occurs here.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
import zipfile
import io
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import URLError

DATASET_ID = "mattcrawford/world-football-match-results"
DATASET_VERSION = "1.0.0"
REVISION = "4ad335e69bb3b8abe2e01a563486a5c399f9e1dd"
ARCHIVE_NAME = "wfd-match-results-v1.0.0.zip"
EXPECTED_ARCHIVE_SHA256 = "cdaa881c3e5816bc729d7e0f2050644899f4092f007099f55aa418ec11eaddb8"
DATASET_LICENSE = "CC BY 4.0"
DATASET_DOI = "10.5281/zenodo.24420784"
ATTRIBUTION = "Matt Crawford, World Football Database; DOI: 10.5281/zenodo.24420784"
MAX_ARCHIVE_BYTES = 20 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 50 * 1024 * 1024


def archive_url() -> str:
    return (
        "https://huggingface.co/datasets/"
        f"{DATASET_ID}/resolve/{REVISION}/{ARCHIVE_NAME}?download=true"
    )


def _sha256(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _validate_zip(payload: bytes) -> list[str]:
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            files = [item for item in archive.infolist() if not item.is_dir()]
            if not files:
                raise ValueError("WFD archive contains no files")
            if sum(item.file_size for item in files) > MAX_UNCOMPRESSED_BYTES:
                raise ValueError("WFD archive exceeds uncompressed size limit")
            names: list[str] = []
            seen_names: set[str] = set()
            for item in files:
                name = item.filename.replace(chr(92), "/")
                parts = name.split("/")
                # Duplicate ZIP names make member selection ambiguous and can
                # cause the audited member to differ from the imported one.
                if name in seen_names:
                    raise ValueError(f"duplicate WFD archive member path: {item.filename}")
                seen_names.add(name)
                # Reject POSIX absolute paths, Windows drive paths, and traversal.
                if (
                    name.startswith("/")
                    or (parts and ":" in parts[0])
                    or any(part in {"", ".", ".."} for part in parts)
                ):
                    raise ValueError(f"unsafe WFD archive member path: {item.filename}")
                if item.file_size and item.compress_size == 0:
                    raise ValueError("invalid WFD archive compression metadata")
                if item.compress_size and item.file_size / item.compress_size > 200:
                    raise ValueError("WFD archive compression ratio exceeds limit")
                names.append(name)
            corrupt = archive.testzip()
            if corrupt:
                raise ValueError(f"corrupt WFD archive member: {corrupt}")
            if "data/matches.csv" not in names:
                raise ValueError("pinned WFD archive does not contain data/matches.csv")
            return names
    except zipfile.BadZipFile as exc:
        raise ValueError("download is not a valid ZIP archive") from exc


def acquire_wfd_release(
    destination: str | Path,
    *,
    expected_sha256: str | None = None,
    timeout: float = 30.0,
) -> dict[str, object]:
    """Download exact release revision; reject any checksum or ZIP mismatch."""
    pinned_sha256 = EXPECTED_ARCHIVE_SHA256 if expected_sha256 is None else expected_sha256
    target = Path(destination)
    manifest_path = target.with_suffix(target.suffix + ".manifest.json")
    if target.exists() or manifest_path.exists():
        raise FileExistsError("refusing to overwrite existing WFD archive or manifest")
    request = urllib.request.Request(
        archive_url(),
        headers={"User-Agent": "OMEGAPLUS-WFD-acquirer/1.0"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            declared = response.headers.get("Content-Length")
            if declared and int(declared) > MAX_ARCHIVE_BYTES:
                raise ValueError("WFD archive exceeds configured download limit")
            payload = response.read(MAX_ARCHIVE_BYTES + 1)
    except URLError as exc:
        raise OSError(f"WFD release download failed: {exc}") from exc
    if len(payload) > MAX_ARCHIVE_BYTES:
        raise ValueError("WFD archive exceeds configured download limit")
    actual = _sha256(payload)
    if actual != pinned_sha256:
        raise ValueError(
            "WFD archive SHA-256 mismatch: expected configured digest, "
            f"received {actual}"
        )
    members = _validate_zip(payload)
    metadata: dict[str, object] = {
        "manifest_version": 1,
        "dataset_id": DATASET_ID,
        "dataset_version": DATASET_VERSION,
        "revision": REVISION,
        "archive_name": ARCHIVE_NAME,
        "archive_url": archive_url(),
        "archive_sha256": actual,
        "archive_bytes": len(payload),
        "archive_members": members,
        "dataset_license": DATASET_LICENSE,
        "dataset_doi": DATASET_DOI,
        "required_attribution": ATTRIBUTION,
        "retrieved_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "processing_status": "raw_archive_only_not_extracted_or_training_approved",
    }
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as handle:
        handle.write(payload)
    try:
        with manifest_path.open("x", encoding="utf-8") as handle:
            json.dump(metadata, handle, indent=2, sort_keys=True)
            handle.write("\n")
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return metadata


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-acquire-wfd",
        description="Acquire the checksum-pinned World Football Database v1.0.0 archive.",
    )
    parser.add_argument("--output", required=True, help="New destination ZIP path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        result = acquire_wfd_release(args.output)
    except (OSError, ValueError) as exc:
        print(f"WFD acquisition failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "dataset_id": result["dataset_id"],
        "revision": result["revision"],
        "archive_sha256": result["archive_sha256"],
        "manifest": str(Path(args.output).with_suffix(Path(args.output).suffix + ".manifest.json")),
        "status": result["processing_status"],
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

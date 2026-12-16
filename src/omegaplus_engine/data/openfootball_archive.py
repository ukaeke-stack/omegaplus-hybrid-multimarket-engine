"""Batch parser for pinned OpenFootball source ZIP archives.

The raw ZIP remains untouched. Members are read in place, path-checked, size
bounded, and converted to provenance-preserving JSONL intermediate records.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import stat
import sys
import zipfile
from pathlib import PurePosixPath
from pathlib import Path

from omegaplus_engine.data.football_txt import match_to_dict, parse_football_txt
from omegaplus_engine.data.free_sources import ALLOWED_REPOSITORIES, build_archive_url
from omegaplus_engine.data.source_observation_audit import audit_source_observations

MAX_ARCHIVE_BYTES = 250 * 1024 * 1024
MAX_MEMBER_BYTES = 5 * 1024 * 1024
MAX_TOTAL_TEXT_BYTES = 200 * 1024 * 1024
MAX_MEMBERS = 20_000


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_member_name(name: str) -> str:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if path.is_absolute() or not path.parts or any(part in {"", ".", ".."} for part in path.parts):
        raise ValueError(f"unsafe ZIP member path: {name!r}")
    if re.match(r"^[A-Za-z]:", normalized):
        raise ValueError(f"unsafe ZIP member path: {name!r}")
    return normalized


def _load_manifest(archive: Path, manifest_path: Path) -> dict[str, object]:
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ValueError(f"could not read acquisition manifest: {exc}") from exc
    expected = manifest.get("archive_sha256")
    if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("manifest has no valid archive_sha256")
    actual = _sha256_file(archive)
    if actual != expected:
        raise ValueError("archive SHA-256 does not match acquisition manifest")
    source_id = manifest.get("source_id") or manifest.get("repository")
    if not isinstance(source_id, str) or not source_id.strip():
        raise ValueError("manifest must identify source_id or repository")
    commit = manifest.get("commit")
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("manifest must contain a full immutable commit SHA")
    repository = manifest.get("repository")
    if not isinstance(repository, str) or repository not in ALLOWED_REPOSITORIES:
        raise ValueError("manifest repository is not in the approved OpenFootball acquisition allowlist")
    expected_license = ALLOWED_REPOSITORIES[repository]
    if manifest.get("declared_repository_license") != expected_license:
        raise ValueError("manifest declared repository licence does not match the acquisition allowlist")
    expected_url = build_archive_url(repository, commit)
    if manifest.get("archive_url") != expected_url:
        raise ValueError("manifest archive_url does not match the pinned repository and commit")
    if manifest.get("archive_file") != archive.name:
        raise ValueError("manifest archive_file does not match the supplied archive")
    if manifest.get("processing_status") != "raw_archive_only_not_parsed_or_training_approved":
        raise ValueError("manifest processing status is missing or not raw-only")
    if source_id != repository:
        raise ValueError("manifest source identifier must match its allowlisted repository")
    return {**manifest, "source_id": source_id, "verified_archive_sha256": actual}


def process_archive(
    archive_path: str | Path,
    manifest_path: str | Path,
    output_path: str | Path,
) -> dict[str, object]:
    """Parse eligible .txt members and write JSONL plus an audit report."""
    archive = Path(archive_path)
    manifest_file = Path(manifest_path)
    output = Path(output_path)
    report_path = output.with_suffix(output.suffix + ".report.json")
    if not archive.is_file():
        raise FileNotFoundError(archive)
    if archive.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("archive exceeds configured size limit")
    if output.exists() or report_path.exists():
        raise FileExistsError("refusing to overwrite batch output or report")

    provenance = _load_manifest(archive, manifest_file)
    source_id = str(provenance["source_id"])
    parsed_rows: list[dict[str, object]] = []
    files_seen = files_candidate = files_parsed = 0
    ignored_rows = date_rows = total_bytes = 0
    errors: list[dict[str, str]] = []

    try:
        with zipfile.ZipFile(archive) as zf:
            members = [item for item in zf.infolist() if not item.is_dir()]
            if len(members) > MAX_MEMBERS:
                raise ValueError("archive contains too many members")
            if zf.testzip() is not None:
                raise ValueError("archive contains a corrupt ZIP member")
            # Validate every member before processing any content. Unsafe paths
            # and links invalidate the archive rather than becoming soft errors.
            for info in members:
                _safe_member_name(info.filename)
                if stat.S_ISLNK(info.external_attr >> 16):
                    raise ValueError("symbolic-link ZIP members are not accepted")
            for info in members:
                files_seen += 1
                try:
                    member_name = _safe_member_name(info.filename)
                    mode = info.external_attr >> 16
                    if stat.S_ISLNK(mode):
                        raise ValueError("symbolic-link ZIP members are not accepted")
                    if not member_name.lower().endswith(".txt"):
                        continue
                    if info.file_size > MAX_MEMBER_BYTES:
                        raise ValueError("text member exceeds per-file size limit")
                    total_bytes += info.file_size
                    if total_bytes > MAX_TOTAL_TEXT_BYTES:
                        raise ValueError("total text members exceed size limit")
                    raw = zf.read(info)
                    text_value = raw.decode("utf-8-sig")
                    if not any(line.startswith("=") for line in text_value.splitlines()) or not re.search(r"\s+v\s+", text_value):
                        continue
                    files_candidate += 1
                    result = parse_football_txt(
                        text_value, source_id=source_id, source_path=member_name
                    )
                    files_parsed += 1
                    ignored_rows += result.ignored_scoreless_or_unsettled_rows
                    date_rows += result.date_rows
                    parsed_rows.extend(match_to_dict(row) for row in result.parsed_matches)
                except (UnicodeError, RuntimeError, zipfile.BadZipFile) as exc:
                    errors.append({"member": info.filename, "error": str(exc)})

    except zipfile.BadZipFile as exc:
        raise ValueError("input is not a valid ZIP archive") from exc

    output.parent.mkdir(parents=True, exist_ok=True)
    payload_lines = [json.dumps(row, ensure_ascii=False, sort_keys=True) for row in parsed_rows]
    observation_audit = audit_source_observations(output)
    report: dict[str, object] = {
        "batch_parser": "openfootball_archive_batch_v1",
        "repository": provenance.get("repository"),
        "commit": provenance["commit"],
        "archive_sha256": provenance["verified_archive_sha256"],
        "source_id": source_id,
        "archive_file": archive.name,
        "files_seen": files_seen,
        "candidate_text_files": files_candidate,
        "files_parsed": files_parsed,
        "matches_parsed": len(parsed_rows),
        "ignored_scoreless_or_unsettled_rows": ignored_rows,
        "date_rows": date_rows,
        "decode_or_parse_errors": errors,
        "timezone_conversion": "not_performed",
        "team_alias_resolution": "not_performed",
        "training_eligibility": "not_approved",
        "source_observation_audit": observation_audit,
    }
    with output.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write("\n".join(payload_lines))
        if payload_lines:
            handle.write("\n")
    try:
        with report_path.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, indent=2, ensure_ascii=False, sort_keys=True)
            handle.write("\n")
    except Exception:
        output.unlink(missing_ok=True)
        raise
    return report


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="omegaplus-import-openfootball-archive",
        description="Batch-parse Football.TXT results from a pinned OpenFootball ZIP archive.",
    )
    parser.add_argument("--archive", required=True, help="Immutable acquired ZIP archive")
    parser.add_argument("--manifest", help="Acquisition sidecar; defaults to ARCHIVE.manifest.json")
    parser.add_argument("--output", required=True, help="Destination JSONL path")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    archive = Path(args.archive)
    manifest = Path(args.manifest) if args.manifest else archive.with_suffix(archive.suffix + ".manifest.json")
    try:
        report = process_archive(archive, manifest, args.output)
    except (OSError, ValueError) as exc:
        print(f"OpenFootball archive import failed: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

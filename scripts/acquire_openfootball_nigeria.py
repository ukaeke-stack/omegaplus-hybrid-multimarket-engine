"""Acquire a bounded, immutable OpenFootball Nigeria archive pilot.

Raw source bytes are preserved separately from parsed profiles. This pilot never
writes to the canonical match store and never grants training eligibility.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import tempfile
import re
from urllib.parse import urlsplit
import urllib.request

SOURCE_COMMIT_RE = re.compile(r"^[0-9a-f]{40}$")
GIT_BLOB_RE = re.compile(r"^[0-9a-f]{40}$")
MAX_SOURCE_BYTES = 2_000_000
TIMEOUT_SECONDS = 20
MANIFEST_SCHEMA = "omegaplus-openfootball-nigeria-pilot-v1"


def _load_parser():
    path = Path(__file__).with_name("parse_openfootball_txt.py")
    spec = importlib.util.spec_from_file_location("omegaplus_openfootball_parser", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("could not load the OpenFootball parser")
    module = importlib.util.module_from_spec(spec)
    import sys
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def validate_manifest(data: object) -> dict:
    if not isinstance(data, dict) or set(data) != {
        "schema", "source_repository", "source_commit", "license",
        "license_evidence", "entries"
    }:
        raise ValueError("manifest fields do not match the required schema")
    if data["schema"] != MANIFEST_SCHEMA:
        raise ValueError("unsupported manifest schema")
    if data["source_repository"] != "openfootball/world":
        raise ValueError("source repository is not allowlisted")
    commit = data["source_commit"]
    if not isinstance(commit, str) or not SOURCE_COMMIT_RE.fullmatch(commit):
        raise ValueError("source_commit must be a full immutable commit SHA")
    if data["license"] != "CC0-1.0":
        raise ValueError("source licence is not the approved CC0-1.0 licence")
    evidence = data["license_evidence"]
    expected_evidence = (
        f"https://github.com/openfootball/world/blob/{commit}/LICENSE.md"
    )
    if evidence != expected_evidence:
        raise ValueError("licence evidence must point to the pinned source commit")
    entries = data["entries"]
    if not isinstance(entries, list) or not entries:
        raise ValueError("manifest entries must be a non-empty list")
    if len(entries) > 16:
        raise ValueError("manifest exceeds the 16-season acquisition bound")
    seasons, paths = set(), set()
    for entry in entries:
        if not isinstance(entry, dict) or set(entry) != {
            "season", "path", "git_blob_sha1"
        }:
            raise ValueError("each entry must contain season, path and git_blob_sha1")
        season, path, blob = entry["season"], entry["path"], entry["git_blob_sha1"]
        if not isinstance(season, str) or not re.fullmatch(r"\d{4}-\d{2}", season):
            raise ValueError("season must use YYYY-YY format")
        if not isinstance(path, str):
            raise ValueError("source path must be text")
        parsed = PurePosixPath(path)
        if (parsed.is_absolute() or ".." in parsed.parts or
                not path.startswith("africa/nigeria/") or
                parsed.suffix != ".txt"):
            raise ValueError("source path is outside the Nigeria text archive")
        if season in seasons or path in paths:
            raise ValueError("duplicate season or source path in manifest")
        if parsed.name != f"{season}_ng1.txt":
            raise ValueError("source filename does not match its declared season")
        if not isinstance(blob, str) or not GIT_BLOB_RE.fullmatch(blob):
            raise ValueError("git_blob_sha1 must be a full lowercase SHA-1")
        seasons.add(season)
        paths.add(path)
    return data


def git_blob_sha1(raw: bytes) -> str:
    header = f"blob {len(raw)}\0".encode("ascii")
    return hashlib.sha1(header + raw).hexdigest()


def fetch_source(url: str) -> bytes:
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.hostname != "raw.githubusercontent.com"
            or parsed.username or parsed.password or parsed.port not in (None, 443)
            or parsed.query or parsed.fragment
            or not re.fullmatch(
                r"/openfootball/world/[0-9a-f]{40}/africa/nigeria/\\d{4}-\\d{2}_ng1\\.txt",
                parsed.path,
            )):
        raise ValueError("source URL is outside the pinned raw GitHub host and Nigeria season path")
    request = urllib.request.Request(
        url, headers={"User-Agent": "OMEGAPLUS-archive-audit/1.0"}
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        status = response.getcode()
        if status != 200:
            raise ValueError(f"source returned HTTP {status}")
        final = urlsplit(response.geturl())
        if (final.scheme != "https" or final.hostname != "raw.githubusercontent.com"
                or final.username or final.password or final.port not in (None, 443)
                or final.path != parsed.path or final.query or final.fragment):
            raise ValueError("source redirected outside the exact pinned URL")
        content_length = response.headers.get("Content-Length")
        if content_length is not None:
            try:
                declared_length = int(content_length)
            except (TypeError, ValueError) as exc:
                raise ValueError("source Content-Length is invalid") from exc
            if declared_length < 1 or declared_length > MAX_SOURCE_BYTES:
                raise ValueError("source Content-Length exceeds the bounded size limit")
        if response.headers.get_content_type() not in {"text/plain", "application/octet-stream"}:
            raise ValueError("source response has an unexpected content type")
        raw = response.read(MAX_SOURCE_BYTES + 1)
    if not raw or len(raw) > MAX_SOURCE_BYTES:
        raise ValueError("source is empty or exceeds the bounded size limit")
    return raw


def profile_entry(entry: dict, raw: bytes, parser) -> dict:
    if git_blob_sha1(raw) != entry["git_blob_sha1"]:
        raise ValueError(f"Git blob SHA-1 mismatch for {entry['path']}")
    sha256 = hashlib.sha256(raw).hexdigest()
    try:
        source_text = raw.decode("utf-8-sig", errors="strict")
    except UnicodeDecodeError as exc:
        raise ValueError(f"source is not valid UTF-8: {entry['path']}") from exc
    title, matches = parser.parse_football_txt(source_text)
    season_token = f"{entry['season'][:4]}/20{entry['season'][5:]}"
    if season_token not in title:
        raise ValueError(f"season title mismatch for {entry['path']}")
    profile = parser.profile_matches(matches)
    groups: dict[tuple, list[dict]] = {}
    for row in matches:
        key = (row.season, row.matchday, row.match_date,
               row.home_team.casefold(), row.away_team.casefold())
        groups.setdefault(key, []).append({
            "source_line": row.source_line,
            "home_team": row.home_team,
            "away_team": row.away_team,
            "score": f"{row.home_goals}-{row.away_goals}",
        })
    quarantine = [
        {"identity": list(key), "candidates": rows,
         "conflicting_scores": len({r["score"] for r in rows}) > 1}
        for key, rows in sorted(groups.items(), key=lambda item: repr(item[0]))
        if len(rows) > 1
    ]
    return {
        "season": entry["season"],
        "source_path": entry["path"],
        "git_blob_sha1": entry["git_blob_sha1"],
        "sha256": sha256,
        "raw_bytes": len(raw),
        "title": title,
        "profile": profile,
        "matches": [parser.asdict(row) for row in matches],
        "duplicate_quarantine": quarantine,
        "strict_training_eligible_rows": 0,
    }


def atomic_write(path: Path, payload: bytes) -> None:
    """Replace one artifact atomically without exposing a partially written file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=path.parent
    )
    temporary = Path(temporary_name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    except BaseException:
        try:
            temporary.unlink(missing_ok=True)
        finally:
            raise


def atomic_write_text(path: Path, content: str) -> None:
    atomic_write(path, content.encode("utf-8"))


def acquire(manifest_path: Path, output_dir: Path) -> dict:
    data = validate_manifest(json.loads(manifest_path.read_text(encoding="utf-8")))
    # summary.json is the generation-complete marker. Remove any prior marker
    # before changing artifacts; write a fresh marker only after every season
    # has been acquired and persisted successfully.
    summary_path = output_dir / "summary.json"
    summary_path.unlink(missing_ok=True)
    parser = _load_parser()
    raw_dir, parsed_dir = output_dir / "raw", output_dir / "parsed"
    raw_dir.mkdir(parents=True, exist_ok=True)
    parsed_dir.mkdir(parents=True, exist_ok=True)
    results = []
    for entry in data["entries"]:
        url = (
            "https://raw.githubusercontent.com/openfootball/world/"
            f"{data['source_commit']}/{entry['path']}"
        )
        raw = fetch_source(url)
        report = profile_entry(entry, raw, parser)
        season = entry["season"]
        atomic_write(raw_dir / f"{season}.txt", raw)
        atomic_write_text(
            parsed_dir / f"{season}.json",
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        )
        results.append({
            "season": season,
            "source_path": entry["path"],
            "raw_bytes": report["raw_bytes"],
            "sha256": report["sha256"],
            "git_blob_sha1_verified": True,
            "parsed_rows": report["profile"]["rows"],
            "dated_rows": report["profile"]["dated_rows"],
            "timed_rows": report["profile"]["timed_rows"],
            "timezone_known_rows": report["profile"]["timezone_known_rows"],
            "duplicate_candidate_groups": report["profile"]["duplicate_candidate_groups"],
            "conflicting_duplicate_groups": report["profile"]["conflicting_duplicate_groups"],
            "strict_training_eligible_rows": 0,
        })
    summary = {
        "schema": MANIFEST_SCHEMA,
        "source_repository": data["source_repository"],
        "source_commit": data["source_commit"],
        "license": data["license"],
        "entries": results,
        "total_parsed_rows": sum(row["parsed_rows"] for row in results),
        "strict_training_eligible_rows": 0,
        "canonical_store_promotion": False,
    }
    atomic_write_text(
        summary_path, json.dumps(summary, indent=2) + "\n"
    )
    return summary


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("manifest", type=Path)
    cli.add_argument("--output-dir", type=Path, required=True)
    args = cli.parse_args()
    summary = acquire(args.manifest, args.output_dir)
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""Audit the CC0 OpenFootball Nigeria Premier Football League text archive.

This is a source-quality audit, not a canonical ingest or training-data builder.
It deliberately does not infer missing calendar years or publication times.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path

MATCH_RE = re.compile(
    r"^\s*(?:(?P<time>\d{1,2}:\d{2})\s+)?"
    r"(?P<home>.+?)\s+v\s+(?P<away>.+?)\s+"
    r"(?P<hg>\d+)-(?P<ag>\d+)"
    r"(?:\s+\((?P<hth>\d+)-(?P<hta>\d+)\))?"
    r"(?:\s+\[[^\]]+\])?\s*$"
)
SCORE_TOKEN_RE = re.compile(r"\b\d+\s*-\s*\d+\b")
WEEKDAY = r"(?:Mon|Tue|Wed|Thu|Fri|Sat|Sun)"
ABSOLUTE_DATE_RE = re.compile(rf"^{WEEKDAY}\s+[A-Z][a-z]{{2}}\s+\d{{1,2}}\s+\d{{4}}$")
YEARLESS_DATE_RE = re.compile(rf"^{WEEKDAY}\s+[A-Z][a-z]{{2}}\s+\d{{1,2}}$")
DAY_MONTH_RE = re.compile(r"^\d{1,2}\.\d{1,2}\.$")


def audit_file(path: Path) -> dict:
    raw = path.read_bytes()
    text = raw.decode("utf-8-sig")
    declared = re.search(r"^#\s*Matches\s+(\d+)\s*$", text, re.MULTILINE)
    expected = int(declared.group(1)) if declared else None
    rows = []
    malformed = []
    date_kind = "unknown"
    date_context = None
    for line_number, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", "=", "▪")):
            continue
        if ABSOLUTE_DATE_RE.fullmatch(stripped):
            date_kind, date_context = "absolute_year", stripped
            continue
        if YEARLESS_DATE_RE.fullmatch(stripped):
            date_kind, date_context = "yearless_month_name", stripped
            continue
        if DAY_MONTH_RE.fullmatch(stripped):
            date_kind, date_context = "day_month_no_year", stripped
            continue
        match = MATCH_RE.fullmatch(line)
        if match:
            item = match.groupdict()
            home_goals, away_goals = int(item["hg"]), int(item["ag"])
            ht_home = int(item["hth"]) if item["hth"] is not None else None
            ht_away = int(item["hta"]) if item["hta"] is not None else None
            rows.append({
                "line": line_number,
                "date_kind": date_kind,
                "date_context": date_context,
                "time": item["time"],
                "home": item["home"].strip(),
                "away": item["away"].strip(),
                "home_goals": home_goals,
                "away_goals": away_goals,
                "ht_present": ht_home is not None,
                "score_valid": home_goals >= 0 and away_goals >= 0,
                "ht_valid": ht_home is None or (
                    ht_home >= 0 and ht_away >= 0
                    and ht_home <= home_goals and ht_away <= away_goals
                ),
            })
        elif " v " in line and SCORE_TOKEN_RE.search(line):
            malformed.append({"line": line_number, "text": stripped[:240]})

    teams = sorted({r[side] for r in rows for side in ("home", "away")})
    date_counts = Counter(r["date_kind"] for r in rows)
    invalid_scores = sum(not r["score_valid"] for r in rows)
    invalid_ht = sum(not r["ht_valid"] for r in rows)
    duplicates = Counter(
        (r["date_kind"], r["date_context"], r["home"], r["away"]) for r in rows
    )
    duplicate_keys = sum(count > 1 for count in duplicates.values())
    return {
        "file": path.name,
        "season_key": path.stem.removesuffix("_ng1"),
        "sha256": hashlib.sha256(raw).hexdigest(),
        "bytes": len(raw),
        "declared_matches": expected,
        "parsed_matches": len(rows),
        "unique_teams": len(teams),
        "teams": teams,
        "kickoff_time_rows": sum(r["time"] is not None for r in rows),
        "date_precision_rows": dict(sorted(date_counts.items())),
        "half_time_score_rows": sum(r["ht_present"] for r in rows),
        "invalid_score_rows": invalid_scores,
        "invalid_half_time_rows": invalid_ht,
        "duplicate_fixture_keys": duplicate_keys,
        "malformed_match_like_lines": malformed,
        "count_matches_declared": expected is not None and expected == len(rows),
    }


def audit_directory(directory: Path, source_commit: str | None = None) -> dict:
    paths = sorted(directory.glob("*_ng1.txt"))
    if not paths:
        raise ValueError(f"No NPFL first-division files found in {directory}")
    reports = [audit_file(path) for path in paths]
    all_rows = sum(r["parsed_matches"] for r in reports)
    declared_rows = sum(r["declared_matches"] or 0 for r in reports)
    return {
        "source": "openfootball/world",
        "source_path": "africa/nigeria/*_ng1.txt",
        "source_commit": source_commit,
        "licence": "CC0-1.0 (upstream repository declaration)",
        "files": len(reports),
        "parsed_match_rows": all_rows,
        "declared_match_rows": declared_rows,
        "kickoff_time_rows": sum(r["kickoff_time_rows"] for r in reports),
        "absolute_year_date_rows": sum(r["date_precision_rows"].get("absolute_year", 0) for r in reports),
        "yearless_date_rows": sum(
            r["date_precision_rows"].get("day_month_no_year", 0)
            + r["date_precision_rows"].get("yearless_month_name", 0)
            for r in reports
        ),
        "invalid_score_rows": sum(r["invalid_score_rows"] for r in reports),
        "invalid_half_time_rows": sum(r["invalid_half_time_rows"] for r in reports),
        "duplicate_fixture_keys": sum(r["duplicate_fixture_keys"] for r in reports),
        "malformed_match_like_lines": sum(len(r["malformed_match_like_lines"]) for r in reports),
        "files_with_declared_count_mismatch": [
            r["file"] for r in reports if not r["count_matches_declared"]
        ],
        "season_reports": reports,
        "strict_training_eligible_rows": 0,
        "training_blocker": (
            "The source has no per-match result-publication/availability evidence "
            "and no consistent exact kickoff instant for all seasons."
        ),
        "policy": "Research/cross-check only; do not silently infer years or UTC offsets.",
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--directory", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-commit")
    args = parser.parse_args()
    report = audit_directory(args.directory, args.source_commit)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "files": report["files"],
        "parsed_match_rows": report["parsed_match_rows"],
        "declared_match_rows": report["declared_match_rows"],
        "kickoff_time_rows": report["kickoff_time_rows"],
        "absolute_year_date_rows": report["absolute_year_date_rows"],
        "yearless_date_rows": report["yearless_date_rows"],
        "invalid_score_rows": report["invalid_score_rows"],
        "invalid_half_time_rows": report["invalid_half_time_rows"],
        "duplicate_fixture_keys": report["duplicate_fixture_keys"],
        "malformed_match_like_lines": report["malformed_match_like_lines"],
        "strict_training_eligible_rows": 0,
    }, indent=2))
    failures = (
        report["files_with_declared_count_mismatch"]
        or report["invalid_score_rows"]
        or report["invalid_half_time_rows"]
        or report["duplicate_fixture_keys"]
        or report["malformed_match_like_lines"]
    )
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

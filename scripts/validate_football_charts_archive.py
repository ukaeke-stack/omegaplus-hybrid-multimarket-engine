#!/usr/bin/env python3
"""Validate the pinned Football Charts 2026.10 open results archive.

This is an acquisition/integrity audit only. It does not establish per-match
result publication times or make records eligible for point-in-time training.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import date, datetime
from pathlib import Path

EXPECTED_ROWS = 76_991
EXPECTED_MD5 = "0b0a72c2c316e6b7a3f522d2e3fb258f"
REQUIRED_COLUMNS = {
    "league", "league_name", "country", "season", "match_date", "time",
    "kickoff_utc", "home_team", "away_team", "ht_result", "ft_result",
    "home_goals", "away_goals", "total_goals", "result",
    "first_goal_time", "all_goal_times",
}


def digest(path: Path, algorithm: str) -> str:
    h = hashlib.new(algorithm)
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def parse_score(value: str) -> tuple[int, int] | None:
    try:
        left, right = value.split(":", 1)
        a, b = int(left), int(right)
        if a < 0 or b < 0:
            return None
        return a, b
    except (ValueError, AttributeError):
        return None


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("csv_path", type=Path)
    parser.add_argument("--report", type=Path, default=Path("football_charts_validation.json"))
    args = parser.parse_args()

    path = args.csv_path
    if not path.is_file():
        raise SystemExit(f"Dataset file not found: {path}")

    md5 = digest(path, "md5")
    sha256 = digest(path, "sha256")
    counts = Counter()
    duplicate_keys: set[tuple[str, ...]] = set()
    seen_keys: set[tuple[str, ...]] = set()
    key_scores: dict[tuple[str, ...], tuple[int, int]] = {}
    conflicting_duplicate_keys: set[tuple[str, ...]] = set()
    kickoff_min = None
    kickoff_max = None
    competitions: set[str] = set()
    countries: set[str] = set()

    with path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        columns = set(reader.fieldnames or [])
        missing_columns = sorted(REQUIRED_COLUMNS - columns)
        if missing_columns:
            raise SystemExit(f"Missing required columns: {missing_columns}")

        for row in reader:
            counts["rows"] += 1
            league = (row.get("league") or "").strip()
            season = (row.get("season") or "").strip()
            home = (row.get("home_team") or "").strip()
            away = (row.get("away_team") or "").strip()
            competitions.add(league)
            countries.add((row.get("country") or "").strip())

            kickoff = (row.get("kickoff_utc") or "").strip()
            match_date = (row.get("match_date") or "").strip()
            if not kickoff:
                counts["kickoff_missing"] += 1
            else:
                try:
                    parsed = datetime.fromisoformat(kickoff.replace("Z", "+00:00"))
                    if parsed.tzinfo is None or parsed.utcoffset() is None:
                        counts["kickoff_timezone_missing"] += 1
                    else:
                        counts["kickoff_valid"] += 1
                        iso = parsed.isoformat()
                        kickoff_min = iso if kickoff_min is None or iso < kickoff_min else kickoff_min
                        kickoff_max = iso if kickoff_max is None or iso > kickoff_max else kickoff_max
                        if match_date and parsed.date().isoformat() != match_date:
                            counts["kickoff_date_mismatch"] += 1
                except ValueError:
                    counts["kickoff_invalid"] += 1

            if match_date:
                try:
                    date.fromisoformat(match_date)
                except ValueError:
                    counts["match_date_invalid"] += 1
            else:
                counts["match_date_missing"] += 1

            key = (league, season, kickoff, home, away)
            if all(key):
                if key in seen_keys:
                    duplicate_keys.add(key)
                    counts["duplicate_fixture_rows_after_first"] += 1
                else:
                    seen_keys.add(key)

            try:
                hg, ag, tg = int(row["home_goals"]), int(row["away_goals"]), int(row["total_goals"])
                if min(hg, ag, tg) < 0 or hg + ag != tg:
                    counts["score_total_mismatch"] += 1
                expected_result = "H" if hg > ag else "A" if ag > hg else "D"
                if row["result"].strip() != expected_result:
                    counts["result_code_mismatch"] += 1
                ft = parse_score((row.get("ft_result") or "").strip())
                if ft is None or ft != (hg, ag):
                    counts["ft_result_mismatch"] += 1
                if all(key):
                    prior = key_scores.get(key)
                    if prior is None:
                        key_scores[key] = (hg, ag)
                    elif prior != (hg, ag):
                        conflicting_duplicate_keys.add(key)
            except (ValueError, TypeError):
                counts["score_invalid"] += 1

            ht = parse_score((row.get("ht_result") or "").strip())
            if ht is None:
                counts["halftime_score_invalid_or_missing"] += 1
            else:
                try:
                    hg, ag = int(row["home_goals"]), int(row["away_goals"])
                    if ht[0] > hg or ht[1] > ag:
                        counts["halftime_exceeds_fulltime"] += 1
                except (ValueError, TypeError):
                    pass

            goal_times = (row.get("all_goal_times") or "").strip()
            if goal_times:
                try:
                    parsed_times = [int(x.strip()) for x in goal_times.split(",") if x.strip()]
                    if any(x < 1 for x in parsed_times):
                        counts["goal_time_invalid"] += 1
                    if len(parsed_times) != int(row["total_goals"]):
                        counts["goal_time_count_mismatch"] += 1
                except ValueError:
                    counts["goal_time_invalid"] += 1
            elif (row.get("first_goal_time") or "").strip():
                counts["goal_timing_partial"] += 1

    summary = {
        "dataset": "Football Match Results and Goal Timing, 92 Leagues (2023-2026)",
        "doi": "10.5281/zenodo.23348754",
        "version": "2026.10",
        "license": "CC BY 4.0",
        "attribution": "Devetak, D. (2026), Football Charts",
        "source_file": path.name,
        "published_md5_expected": EXPECTED_MD5,
        "downloaded_md5": md5,
        "downloaded_sha256": sha256,
        "published_md5_match": md5 == EXPECTED_MD5,
        "expected_rows": EXPECTED_ROWS,
        "observed_rows": counts["rows"],
        "row_count_match": counts["rows"] == EXPECTED_ROWS,
        "competition_count": len(competitions),
        "country_count": len(countries),
        "kickoff_utc_min": kickoff_min,
        "kickoff_utc_max": kickoff_max,
        "quality_counts": dict(sorted(counts.items())),
        "duplicate_fixture_key_count": len(duplicate_keys),
        "conflicting_duplicate_fixture_key_count": len(conflicting_duplicate_keys),
        "label_archive_candidate_rows_before_availability_gate": max(
            0, counts["rows"] - counts["kickoff_missing"] - counts["kickoff_invalid"]
            - counts["kickoff_timezone_missing"] - counts["duplicate_fixture_rows_after_first"]
            - counts["score_invalid"]
            - counts["score_total_mismatch"] - counts["result_code_mismatch"]
            - counts["ft_result_mismatch"]
        ),
        "strict_training_eligible_rows": 0,
        "training_eligibility_note": (
            "This release has no per-match result-publication/availability timestamp. "
            "Kickoff timestamps alone do not establish point-in-time feature availability."
        ),
    }
    args.report.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(summary, indent=2))

    critical = (
        not summary["published_md5_match"]
        or not summary["row_count_match"]
        or counts["kickoff_invalid"] > 0
        or counts["kickoff_timezone_missing"] > 0
        or counts["score_invalid"] > 0
        or counts["score_total_mismatch"] > 0
        or counts["result_code_mismatch"] > 0
        or counts["ft_result_mismatch"] > 0
        or counts["kickoff_date_mismatch"] > 0
    )
    return 1 if critical else 0


if __name__ == "__main__":
    raise SystemExit(main())

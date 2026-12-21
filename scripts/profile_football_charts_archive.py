#!/usr/bin/env python3
"""Produce a competition-level coverage profile for the pinned Football Charts archive.

This is descriptive dataset triage only. Over-2.5 rates are historical base
rates, not forecasts, and the report does not establish point-in-time eligibility.
"""
from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from datetime import date, datetime
from pathlib import Path


def _integer(value: str) -> int | None:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _score(value: str) -> tuple[int, int] | None:
    try:
        home, away = value.split(":", 1)
        left, right = int(home), int(away)
    except (AttributeError, ValueError):
        return None
    if left < 0 or right < 0:
        return None
    return left, right


def _aware_timestamp(value: str) -> bool:
    if not value:
        return False
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return parsed.tzinfo is not None and parsed.utcoffset() is not None


def profile_archive(csv_path: Path) -> dict:
    if not csv_path.is_file():
        raise FileNotFoundError(csv_path)

    groups: dict[tuple[str, str, str], dict] = defaultdict(lambda: {
        "matches": 0, "kickoff_valid": 0, "score_valid": 0,
        "over_2_5": 0, "halftime_valid": 0, "goal_timing_complete": 0,
        "seasons": set(), "dates": [],
    })
    countries: dict[str, dict] = defaultdict(lambda: {
        "matches": 0, "competitions": set(),
    })
    totals = {
        "rows": 0, "kickoff_valid": 0, "score_valid": 0,
        "over_2_5": 0, "halftime_valid": 0, "goal_timing_complete": 0,
    }
    required = {
        "league", "league_name", "country", "season", "match_date",
        "kickoff_utc", "home_goals", "away_goals", "total_goals",
        "ft_result", "ht_result", "all_goal_times",
    }
    with csv_path.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        missing = sorted(required - set(reader.fieldnames or []))
        if missing:
            raise ValueError(f"archive missing required columns: {missing}")
        source_rows = list(reader)

    fixture_keys = []
    key_counts = Counter()
    for row in source_rows:
        key = (
            (row.get("league") or "").strip(),
            (row.get("season") or "").strip(),
            (row.get("kickoff_utc") or "").strip(),
            (row.get("home_team") or "").strip(),
            (row.get("away_team") or "").strip(),
        )
        fixture_keys.append(key)
        if all(key):
            key_counts[key] += 1
    duplicate_keys = {key for key, count in key_counts.items() if count > 1}
    quarantined_rows = sum(count for key, count in key_counts.items() if key in duplicate_keys)
    unique_rows = [
        row for row, key in zip(source_rows, fixture_keys)
        if not all(key) or key not in duplicate_keys
    ]

    for row in unique_rows:
            totals["rows"] += 1
            country = (row.get("country") or "").strip()
            league = (row.get("league") or "").strip()
            league_name = (row.get("league_name") or "").strip()
            season = (row.get("season") or "").strip()
            match_date = (row.get("match_date") or "").strip()
            key = (country, league, league_name)
            item = groups[key]
            item["matches"] += 1
            item["seasons"].add(season) if season else None
            countries[country]["matches"] += 1
            countries[country]["competitions"].add(league)

            if _aware_timestamp((row.get("kickoff_utc") or "").strip()):
                item["kickoff_valid"] += 1
                totals["kickoff_valid"] += 1
            try:
                parsed_date = date.fromisoformat(match_date)
                item["dates"].append(parsed_date.isoformat())
            except ValueError:
                pass

            home = _integer((row.get("home_goals") or "").strip())
            away = _integer((row.get("away_goals") or "").strip())
            total = _integer((row.get("total_goals") or "").strip())
            ft = _score((row.get("ft_result") or "").strip())
            score_ok = (
                home is not None and away is not None and total is not None
                and home + away == total and ft == (home, away)
            )
            if score_ok:
                item["score_valid"] += 1
                totals["score_valid"] += 1
                if total >= 3:
                    item["over_2_5"] += 1
                    totals["over_2_5"] += 1

                ht = _score((row.get("ht_result") or "").strip())
                if ht is not None and ht[0] <= home and ht[1] <= away:
                    item["halftime_valid"] += 1
                    totals["halftime_valid"] += 1

                goal_times = (row.get("all_goal_times") or "").strip()
                if total == 0 and not goal_times:
                    item["goal_timing_complete"] += 1
                    totals["goal_timing_complete"] += 1
                elif goal_times:
                    try:
                        times = [int(part.strip()) for part in goal_times.split(",") if part.strip()]
                        if len(times) == total and all(1 <= minute <= 130 for minute in times):
                            item["goal_timing_complete"] += 1
                            totals["goal_timing_complete"] += 1
                    except ValueError:
                        pass

    competition_rows = []
    for (country, league, league_name), item in groups.items():
        valid = item["score_valid"]
        competition_rows.append({
            "country": country,
            "league": league,
            "league_name": league_name,
            "matches": item["matches"],
            "seasons": sorted(item["seasons"]),
            "season_count": len(item["seasons"]),
            "first_match_date": min(item["dates"]) if item["dates"] else None,
            "last_match_date": max(item["dates"]) if item["dates"] else None,
            "kickoff_valid": item["kickoff_valid"],
            "kickoff_coverage": round(item["kickoff_valid"] / item["matches"], 6),
            "score_valid": valid,
            "over_2_5_count": item["over_2_5"],
            "over_2_5_base_rate": round(item["over_2_5"] / valid, 6) if valid else None,
            "halftime_valid": item["halftime_valid"],
            "goal_timing_complete": item["goal_timing_complete"],
        })
    competition_rows.sort(key=lambda row: (-row["matches"], row["country"], row["league"]))

    country_rows = [
        {
            "country": country,
            "matches": item["matches"],
            "competition_count": len(item["competitions"]),
            "competitions": sorted(item["competitions"]),
        }
        for country, item in countries.items()
    ]
    country_rows.sort(key=lambda row: (-row["matches"], row["country"]))

    score_valid = totals["score_valid"]
    return {
        "dataset": "Football Charts 2026.10",
        "source_file": csv_path.name,
        "profile_type": "descriptive_coverage_and_label_quality",
        "duplicate_handling": "all rows sharing a duplicate fixture key are quarantined from profile rates",
        "totals": {
            **totals,
            "source_rows": len(source_rows),
            "duplicate_fixture_keys_quarantined": len(duplicate_keys),
            "duplicate_rows_quarantined": quarantined_rows,
            "rows_without_complete_fixture_key": sum(not all(key) for key in fixture_keys),
            "competition_count": len(groups),
            "country_count": len(countries),
            "over_2_5_base_rate": round(totals["over_2_5"] / score_valid, 6) if score_valid else None,
            "kickoff_coverage": round(totals["kickoff_valid"] / totals["rows"], 6) if totals["rows"] else None,
            "score_valid_coverage": round(score_valid / totals["rows"], 6) if totals["rows"] else None,
        },
        "country_coverage": country_rows,
        "competition_coverage": competition_rows,
        "limitations": [
            "Historical over-2.5 base rates are descriptive, not predictions or betting edges.",
            "Duplicate fixture keys are quarantined, but records without a complete fixture key cannot be deduplicated by this profile.",
            "Competition coverage and row counts do not prove source completeness or independent verification.",
            "Kickoff timestamps do not prove when result labels or historical features became available.",
            "Strict point-in-time training eligibility is not measured or increased by this profile.",
        ],
        "strict_training_eligible_rows": 0,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("csv_path", type=Path)
    parser.add_argument("--report", type=Path, default=Path("football_charts_coverage_profile.json"))
    args = parser.parse_args()
    report = profile_archive(args.csv_path)
    args.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["totals"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

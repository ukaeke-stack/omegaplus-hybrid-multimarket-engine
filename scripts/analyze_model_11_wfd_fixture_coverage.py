"""Describe fixture-count and home/away coverage in weak MODEL-11 seasons.

This is a descriptive snapshot audit. It does not infer a season schedule,
missing results, publication chronology, or predictive validity.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path


def summarize_fixture_coverage(rows):
    by_team = defaultdict(lambda: Counter())
    dates = []
    for row in rows:
        home, away = row["home_team"].strip(), row["away_team"].strip()
        if not home or not away:
            continue
        by_team[home]["home"] += 1
        by_team[away]["away"] += 1
        if row.get("match_date"):
            dates.append(row["match_date"])
    teams = []
    for name, counts in sorted(by_team.items(), key=lambda x: x[0].casefold()):
        h, a = counts["home"], counts["away"]
        teams.append({
            "team": name, "home_fixtures": h, "away_fixtures": a,
            "total_fixtures": h + a, "home_away_count_gap": abs(h - a),
        })
    totals = [x["total_fixtures"] for x in teams]
    gaps = [x["home_away_count_gap"] for x in teams]
    return {
        "fixture_rows": len(rows), "team_count": len(teams),
        "date_min": min(dates) if dates else None,
        "date_max": max(dates) if dates else None,
        "team_fixture_count_min": min(totals) if totals else None,
        "team_fixture_count_max": max(totals) if totals else None,
        "team_fixture_count_mean": sum(totals) / len(totals) if totals else None,
        "max_home_away_count_gap": max(gaps) if gaps else None,
        "teams_with_home_away_gap_at_least_2": sum(g >= 2 for g in gaps),
        "teams": teams,
    }


def build_report(csv_path, baseline, expected_sha256, approved_licences):
    digest = hashlib.sha256(csv_path.read_bytes()).hexdigest()
    if digest != expected_sha256:
        raise ValueError(f"canonical snapshot SHA256 mismatch: {digest}")
    approved = {x.casefold() for x in approved_licences}
    selected = []
    for group in baseline.get("season_groups", []):
        fitted = [x for x in group.get("split_sample_stability", []) if x.get("status") == "fitted"]
        vals = [x[k] for x in fitted for k in (
            "attack_rank_correlation_between_halves",
            "defence_rank_correlation_between_halves",
        ) if x.get(k) is not None]
        if vals:
            selected.append((group["competition_id"], group["season"]))
    wanted = set(selected)
    groups = defaultdict(list)
    with csv_path.open(newline="", encoding="utf-8-sig") as stream:
        for row in csv.DictReader(stream):
            if row.get("upstream_licence", "").strip().casefold() not in approved:
                continue
            key = (row.get("competition_id", ""), row.get("season", ""))
            if key in wanted:
                groups[key].append(row)
    results = []
    for comp, season in selected:
        rows = groups[(comp, season)]
        results.append({
            "competition_id": comp, "season": season,
            **summarize_fixture_coverage(rows),
        })
    return {
        "analysis_schema": "model-11-wfd-fixture-coverage-v1",
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": {
            "canonical_snapshot_sha256": digest,
            "approved_licences": sorted(approved),
        },
        "selection": {"source": "baseline split-sample report fitted competition-season groups",
                      "group_count": len(results)},
        "season_results": results,
        "interpretation": (
            "Observed fixture and home/away counts only. No expected schedule or "
            "missing-result inference is made."
        ),
        "scientific_status": {
            "strict_wfd_benchmark_eligible_records": 0,
            "chronological_validation_performed": False,
            "predictive_accuracy_established": False,
            "forecasting_authorized": False,
            "production_authorized": False,
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--baseline-report", required=True, type=Path)
    parser.add_argument("--expected-canonical-sha256", required=True)
    parser.add_argument("--approved-training-license", action="append", default=[])
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    baseline = json.loads(args.baseline_report.read_text(encoding="utf-8"))
    report = build_report(args.input, baseline, args.expected_canonical_sha256,
                          args.approved_training_license)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"output": str(args.output), "season_count": len(report["season_results"])}, indent=2))


if __name__ == "__main__":
    main()

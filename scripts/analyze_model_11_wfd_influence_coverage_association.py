"""Join team-omission sensitivity with observed fixture exposure.

Associations are descriptive, not causal or predictive. Inputs are the
checksum-pinned WFD influence and fixture-coverage reports.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from scipy.stats import pearsonr, spearmanr


SENSITIVITY_METRICS = (
    "attack_log_effect_mae_vs_full",
    "defence_log_effect_mae_vs_full",
    "attack_rank_correlation_vs_full",
    "defence_rank_correlation_vs_full",
)


def _correlation(x, y, method):
    if len(x) < 3 or len(set(x)) < 2 or len(set(y)) < 2:
        return {"coefficient": None, "p_value": None, "n": len(x),
                "status": "insufficient_variation_or_sample"}
    result = pearsonr(x, y) if method == "pearson" else spearmanr(x, y)
    coefficient, p_value = float(result.statistic), float(result.pvalue)
    if not math.isfinite(coefficient) or not math.isfinite(p_value):
        return {"coefficient": None, "p_value": None, "n": len(x),
                "status": "non_finite_result"}
    return {"coefficient": coefficient, "p_value": p_value, "n": len(x),
            "status": "descriptive_only"}


def _within_season_centered(rows, exposure_key, outcome_key):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["competition_id"], row["season"])].append(row)
    x_residuals, y_residuals = [], []
    included_seasons = 0
    for group in groups.values():
        valid = [r for r in group if r.get(exposure_key) is not None
                 and r.get(outcome_key) is not None]
        if len(valid) < 3:
            continue
        xs = [float(r[exposure_key]) for r in valid]
        ys = [float(r[outcome_key]) for r in valid]
        if len(set(xs)) < 2 or len(set(ys)) < 2:
            continue
        x_mean, y_mean = sum(xs) / len(xs), sum(ys) / len(ys)
        x_residuals.extend(v - x_mean for v in xs)
        y_residuals.extend(v - y_mean for v in ys)
        included_seasons += 1
    return {
        "pearson": _correlation(x_residuals, y_residuals, "pearson"),
        "included_seasons": included_seasons,
        "method": "pooled_within_season_demeaned_pearson",
    }


def _season_stratified(rows, exposure_key, outcome_key):
    groups = defaultdict(list)
    for row in rows:
        groups[(row["competition_id"], row["season"])].append(row)
    results = []
    for (competition_id, season), group in sorted(groups.items()):
        valid = [r for r in group if r.get(exposure_key) is not None
                 and r.get(outcome_key) is not None]
        xs = [float(r[exposure_key]) for r in valid]
        ys = [float(r[outcome_key]) for r in valid]
        results.append({
            "competition_id": competition_id,
            "season": season,
            "pearson": _correlation(xs, ys, "pearson"),
            "spearman": _correlation(xs, ys, "spearman"),
        })
    return results


def _median(values):
    clean = sorted(float(v) for v in values if v is not None)
    if not clean:
        return None
    middle = len(clean) // 2
    return clean[middle] if len(clean) % 2 else (clean[middle - 1] + clean[middle]) / 2


def _percentile_90(values):
    clean = sorted(float(v) for v in values if v is not None)
    if not clean:
        return None
    index = max(0, math.ceil(0.9 * len(clean)) - 1)
    return clean[index]


def _season_diagnostics(influence, coverage):
    coverage_by_key = {
        (row["competition_id"], row["season"]): row.get("teams", [])
        for row in coverage.get("season_results", [])
    }
    output = []
    for season in influence.get("season_results", []):
        key = (season["competition_id"], season["season"])
        teams = coverage_by_key.get(key, [])
        exposure = [int(t["total_fixtures"]) for t in teams]
        imbalance = [
            abs(int(t["home_away_count_gap"])) / int(t["total_fixtures"])
            for t in teams if int(t["total_fixtures"]) > 0
        ]
        fits = []
        for fit in season.get("regularization_results", []):
            if fit.get("status") != "fitted":
                continue
            omissions = [o for o in fit.get("team_omissions", [])
                         if o.get("status") == "fitted"]
            metric_summary = {}
            for metric in SENSITIVITY_METRICS:
                values = [o.get(metric) for o in omissions if o.get(metric) is not None]
                metric_summary[metric] = {
                    "median": _median(values),
                    "p90": _percentile_90(values),
                    "n": len(values),
                }
            fits.append({
                "regularization": fit["regularization"],
                "omission_count": len(omissions),
                "metrics": metric_summary,
            })
        output.append({
            "competition_id": season["competition_id"],
            "season": season["season"],
            "team_count": len(teams),
            "fixture_exposure": {
                "minimum": min(exposure) if exposure else None,
                "maximum": max(exposure) if exposure else None,
                "unique_team_counts": len(set(exposure)),
            },
            "home_away_imbalance_fraction": {
                "median": _median(imbalance),
                "p90": _percentile_90(imbalance),
            },
            "regularization_results": fits,
        })
    return output


def sha256_file(path: Path) -> str:
    """Return the SHA-256 digest of the exact input file bytes."""
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_expected_sha256(actual: str, expected: str | None, label: str) -> None:
    """Reject an input whose digest differs from an explicitly pinned value."""
    if expected is not None and actual.casefold() != expected.casefold():
        raise ValueError(f"{label} SHA256 mismatch: expected {expected}, got {actual}")


def build_report(influence, coverage, influence_report_sha256=None,
                 fixture_coverage_report_sha256=None):
    coverage_by_season = {
        (r["competition_id"], r["season"]): {
            t["team"].strip().casefold(): t for t in r.get("teams", [])
        } for r in coverage.get("season_results", [])
    }
    joined = []
    for season in influence.get("season_results", []):
        teams = coverage_by_season.get((season["competition_id"], season["season"]), {})
        for fit in season.get("regularization_results", []):
            if fit.get("status") != "fitted":
                continue
            for omission in fit.get("team_omissions", []):
                if omission.get("status") != "fitted":
                    continue
                exposure = teams.get(omission["omitted_team"].strip().casefold())
                if exposure is None:
                    continue
                total = int(exposure["total_fixtures"])
                gap = abs(int(exposure["home_away_count_gap"]))
                joined.append({
                    "competition_id": season["competition_id"],
                    "season": season["season"],
                    "regularization": fit["regularization"],
                    "omitted_team": omission["omitted_team"],
                    "total_fixtures": total,
                    "home_fixtures": exposure["home_fixtures"],
                    "away_fixtures": exposure["away_fixtures"],
                    "home_away_count_gap": gap,
                    "home_away_imbalance_fraction": gap / total if total else None,
                    **{metric: omission.get(metric) for metric in SENSITIVITY_METRICS},
                })
    associations = {}
    for reg in sorted({r["regularization"] for r in joined}):
        subset = [r for r in joined if r["regularization"] == reg]
        associations[str(reg)] = {}
        for metric in SENSITIVITY_METRICS:
            valid = [r for r in subset if r[metric] is not None]
            associations[str(reg)][metric] = {
                "pooled_total_fixture_exposure": {
                    "pearson": _correlation(
                        [float(r["total_fixtures"]) for r in valid],
                        [float(r[metric]) for r in valid], "pearson"),
                    "spearman": _correlation(
                        [float(r["total_fixtures"]) for r in valid],
                        [float(r[metric]) for r in valid], "spearman"),
                },
                "within_season_total_fixture_exposure": _within_season_centered(
                    valid, "total_fixtures", metric),
                "within_season_home_away_imbalance": _within_season_centered(
                    valid, "home_away_imbalance_fraction", metric),
                "season_stratified_total_fixture_exposure": _season_stratified(
                    valid, "total_fixtures", metric),
                "season_stratified_home_away_imbalance": _season_stratified(
                    valid, "home_away_imbalance_fraction", metric),
            }
    return {
        "analysis_schema": "model-11-wfd-influence-coverage-association-v4",
        "created_at_utc": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": {
            "influence_analysis_schema": influence.get("analysis_schema"),
            "fixture_coverage_analysis_schema": coverage.get("analysis_schema"),
            "influence_report_sha256": influence_report_sha256,
            "fixture_coverage_report_sha256": fixture_coverage_report_sha256,
            "digest_algorithm": "sha256",
        },
        "joined_omissions": joined,
        "season_diagnostics": _season_diagnostics(influence, coverage),
        "joined_omission_count": len(joined),
        "associations_by_regularization": associations,
        "interpretation": (
            "Pooled associations may be confounded by season size and competition. "
            "Within-season demeaned associations remove each season's mean exposure "
            "and sensitivity but remain descriptive, dependent observations. Season-stratified "
            "associations are reported separately to expose between-season heterogeneity. Home/away "
            "imbalance is measured as the absolute home-away fixture-count gap divided "
            "by total fixtures. No result establishes causation, uncertainty, temporal "
            "validation, predictive accuracy, or forecasting validity."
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
    parser.add_argument("--influence-report", required=True, type=Path)
    parser.add_argument("--coverage-report", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--expected-influence-sha256")
    parser.add_argument("--expected-coverage-sha256")
    args = parser.parse_args()
    influence_digest = sha256_file(args.influence_report)
    coverage_digest = sha256_file(args.coverage_report)
    verify_expected_sha256(influence_digest, args.expected_influence_sha256,
                            "influence report")
    verify_expected_sha256(coverage_digest, args.expected_coverage_sha256,
                            "fixture coverage report")
    influence = json.loads(args.influence_report.read_text(encoding="utf-8"))
    coverage = json.loads(args.coverage_report.read_text(encoding="utf-8"))
    report = build_report(influence, coverage, influence_digest, coverage_digest)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
    print(json.dumps({"output": str(args.output),
                      "joined_omission_count": report["joined_omission_count"]}, indent=2))


if __name__ == "__main__":
    main()
